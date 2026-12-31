"""Local, append-only checkpoints and checkpoint-bound report bundles.

Each generation seals the exact state hash, the predecessor and either an inline
legacy state or a content-addressed, lossless snapshot or change set. A temporary file is flushed and fsynced before immutable publication;
the small current pointer is replaced only after that publication is durable.
Checksums detect accidental corruption; they do not authenticate a hostile writer.

Use one Store instance during a run. It caches the verified chain and checks file
metadata and pointers before append, avoiding rereading every full state at each
reservation. ``load``, ``recover`` and ``history`` always verify every generation.
Recovery never dispatches, clears, refunds, or replays outstanding work. The
coordinator must retain its charged reservation and explicitly resolve its fate.
"""
from . import secure_io as sio
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import threading
import uuid

from .models import canonical_json, fingerprint
from . import journal
import zlib


FORMAT = "ideayab-durable-1.10-v1"
ARTIFACT_FORMAT = "ideayab-artifacts-1.10-v1"
GENERATION_NAME = re.compile(r"[0-9]{12}\.json\Z")
BUNDLE_NAME = re.compile(r"b[0-9]{12}-[a-f0-9]{32}\Z")


class CheckpointError(ValueError):
    """The local persistence contract could not be established."""


class CheckpointCorruption(CheckpointError):
    """Immutable history or a bound artifact failed verification."""


class RecoveryRequired(CheckpointError):
    """A complete history exists but the mutable projection needs recovery."""


class DurableLockError(CheckpointError):
    """Another writer or an unexamined interrupted writer owns the store."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _copy_json(value):
    return json.loads(canonical_json(value))


def _bytes(value):
    return (canonical_json(value) + "\n").encode("utf-8")


def _safe_ancestors(path):
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise CheckpointError("symlink is not a safe persistence path: " + str(candidate))


def _read_json(path):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise CheckpointCorruption("nonregular persistence file: " + path.name)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "r", encoding="utf-8") as source:
            from .review_contract import loads
            value = loads(source.read())
        if not isinstance(value, dict):
            raise CheckpointCorruption("persistence object required: " + path.name)
        # Reject NaN/Infinity and noncanonical JSON values accepted by json.load.
        canonical_json(value)
        return value
    except FileNotFoundError:
        raise
    except CheckpointError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise CheckpointCorruption("unreadable persistence object: " + path.name) from exc


def _checked_hash(value, field):
    expected = fingerprint({k: v for k, v in value.items() if k != field})
    if value.get(field) != expected:
        raise CheckpointCorruption("checksum mismatch: " + field)


def _outstanding(state):
    inflight = state.get("inflight") if isinstance(state, dict) else None
    if not inflight:
        return []
    task = inflight.get("task", {}) if isinstance(inflight, dict) else {}
    return [{"task_id": task.get("id") if isinstance(task, dict) else None,
             "execution_kind": inflight.get("execution_kind") if isinstance(inflight, dict) else None,
             "disposition": "interrupted_unknown", "charged_reservation_required": True,
             "automatic_replay_allowed": False,
             "resolution": "coordinator must retain charge and explicitly resolve actual outcome"}]


class DurableCheckpointStore:
    """An independent store directory; supplied states are never modified.

    ``fault_hook(event, details)`` is an optional offline fault-injection hook.
    Events occur after fsync/publication boundaries, so tests can model a process
    interruption without transport calls. An actual hard exit leaves the lock;
    releasing it requires its token, a reason, and proven same-host PID absence.
    """

    def __init__(self, directory, fault_hook=None):
        self.path = Path(directory).absolute()
        _safe_ancestors(self.path)
        self.blobs_path = self.path / "blocks"
        self.generations_path = self.path / "generations"
        self.artifacts_path = self.path / "artifacts"
        self.current_path = self.path / "current.json"
        self.first_path = self.path / "first.json"
        self.artifact_current_path = self.path / "artifacts-current.json"
        self.lock_path = self.path / ".lock"
        self.fault_hook = fault_hook
        self._owner = None
        self._depth = 0
        self._lock_token = None
        self._cache = None
        self.directory_fsync_supported = os.name == "posix"

    def generation_path(self, generation):
        if type(generation) is not int or not 1 <= generation < 10**12:
            raise ValueError("positive bounded generation required")
        return self.generations_path / (f"{generation:012d}.json")

    def _event(self, event, **details):
        if self.fault_hook is not None:
            self.fault_hook(event, details)

    def _sync_dir(self, path):
        if os.name != "posix":
            # File fsync and atomic replacement still run. Directory durability
            # is explicitly unverified on this platform, not silently claimed.
            self.directory_fsync_supported = False
            return
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _layout(self):
        _safe_ancestors(self.path)
        created = not self.path.exists()
        sio.mkdir(self.path)
        if created:
            self._sync_dir(self.path.parent)
        for directory in (self.generations_path, self.artifacts_path, self.blobs_path):
            if directory.is_symlink():
                raise CheckpointError("symlink persistence directory")
            if not directory.exists():
                sio.mkdir(directory,exclusive=True)
                self._sync_dir(self.path)
            if not directory.is_dir():
                raise CheckpointError("persistence directory required")

    def _publish(self, path, payload, rotate, before, after, details):
        def event(name):
            if name:
                self._event(name, **(details or {}))
        try:
            sio.publish(path,payload,rotate=rotate,before=lambda:event(before),after=lambda:event(after))
        except FileExistsError as exc:
            raise CheckpointCorruption("immutable destination exists") from exc
        except ValueError as exc:
            raise CheckpointError("unsafe persistence path") from exc

    def _immutable(self, path, payload, *, before=None, after=None, details=None):
        self._publish(path,payload,False,before,after,details)

    def _replace(self, path, payload, *, before=None, after=None, details=None):
        self._publish(path,payload,True,before,after,details)

    @contextmanager
    def lock(self):
        """Exclusive local lock, reentrant only for this process and thread."""
        owner = (os.getpid(), threading.get_ident())
        if self._owner == owner:
            self._depth += 1
            try:
                yield self
            finally:
                self._depth -= 1
            return
        self._layout()
        try:
            sio.mkdir(self.lock_path,exclusive=True)
        except FileExistsError as exc:
            raise DurableLockError("checkpoint store locked; inspect owner and recover explicitly") from exc
        token = uuid.uuid4().hex
        self._owner, self._depth, self._lock_token = owner, 1, token
        try:
            self._immutable(self.lock_path / "owner.json", _bytes({
                "pid": os.getpid(), "host": socket.gethostname(), "token": token, "created_at": _now()}))
            self._sync_dir(self.path)
            yield self
        finally:
            self._owner, self._depth, self._lock_token = None, 0, None
            try:
                recorded = _read_json(self.lock_path / "owner.json")
                if recorded.get("token") != token:
                    raise DurableLockError("lock ownership changed; refusing release")
                sio.remove(self.lock_path / "owner.json")
                sio.remove(self.lock_path,folder=True)
                self._sync_dir(self.path)
            except FileNotFoundError as exc:
                raise DurableLockError("lock disappeared before release") from exc

    def inspect_lock(self):
        """Read ownership without acquiring or deleting an existing lock."""
        _safe_ancestors(self.path)
        if not self.lock_path.exists():
            return None
        if self.lock_path.is_symlink():
            raise DurableLockError("symlink lock refused")
        try:
            result = _read_json(self.lock_path / "owner.json")
        except (FileNotFoundError, CheckpointError) as exc:
            raise DurableLockError("lock owner unknown; manual filesystem inspection required") from exc
        if (type(result.get("pid")) is not int or result["pid"] <= 0 or
                not isinstance(result.get("token"), str) or not isinstance(result.get("host"), str)):
            raise DurableLockError("invalid lock owner; no automatic recovery")
        return result

    def break_stale_lock(self, *, expected_token, reason):
        """Explicitly release only a provably exited same-host POSIX owner."""
        if not isinstance(reason, str) or not reason.strip():
            raise DurableLockError("recovery reason required")
        owner = self.inspect_lock()
        if owner is None or owner["token"] != expected_token:
            raise DurableLockError("stale-lock token mismatch")
        if os.name != "posix" or owner["host"] != socket.gethostname():
            raise DurableLockError("owner liveness unknown on this host/platform")
        try:
            os.kill(owner["pid"], 0)
        except ProcessLookupError:
            pass
        except (PermissionError, OSError) as exc:
            raise DurableLockError("owner liveness unknown") from exc
        else:
            raise DurableLockError("owner process is still alive")
        if self.inspect_lock() != owner:
            raise DurableLockError("lock changed during recovery")
        receipt = {"owner": owner, "reason": reason, "recovered_at": _now(),
                   "method": "same_host_posix_pid_absent", "automatic_replay_allowed": False}
        receipt["sha256"] = fingerprint(receipt)
        self._immutable(self.path / ("lock-recovery-" + uuid.uuid4().hex + ".json"), _bytes(receipt))
        sio.remove(self.lock_path / "owner.json")
        sio.remove(self.lock_path,folder=True)
        self._sync_dir(self.path)
        return receipt

    @staticmethod
    def _receipt(envelope):
        return {k: deepcopy(v) for k, v in envelope.items() if k != "state"}

    @staticmethod
    def _pointer(receipt, kind="current"):
        value = {"format": FORMAT, "kind": kind, "generation": receipt["generation"],
                 "state_sha256": receipt["state_sha256"], "chain_sha256": receipt["chain_sha256"],
                 "filename": f"{receipt['generation']:012d}.json"}
        value["pointer_sha256"] = fingerprint(value)
        return value

    def _read_pointer(self, path, receipt, kind):
        value = _read_json(path)
        _checked_hash(value, "pointer_sha256")
        if value != self._pointer(receipt, kind):
            raise CheckpointCorruption("pointer does not match verified generation: " + path.name)
        return value

    def _names(self):
        return sorted(p for p in self.generations_path.iterdir() if not p.name.startswith(".pending-"))

    def _signatures(self):
        paths=self._names()+sorted(self.blobs_path.iterdir())
        return tuple((p.name,s.st_size,s.st_mtime_ns,s.st_ino,s.st_ctime_ns) for p in paths for s in [p.lstat()])

    def _validate_envelope(self, envelope, generation, previous):
        if (envelope.get("format") != FORMAT or type(envelope.get("generation")) is not int or
                envelope["generation"] != generation or not isinstance(envelope.get("state"), dict) or
                not isinstance(envelope.get("reason"), str) or not envelope["reason"].strip()):
            raise CheckpointCorruption("invalid checkpoint generation contract")
        if envelope.get("previous_chain_sha256") != previous:
            raise CheckpointCorruption("checkpoint chain link mismatch")
        if envelope.get("encoding") not in (None,journal.CODEC):
            raise CheckpointCorruption("unsupported generation codec")
        if "encoding" not in envelope and envelope.get("state_sha256") != fingerprint(envelope["state"]):
            raise CheckpointCorruption("checkpoint state checksum mismatch")
        _checked_hash(envelope, "chain_sha256")

    def _scan(self, *, exhaustive=False):
        history, issues = [], []
        state = None
        first_state = None
        previous = None
        hard = False
        names = self._names()
        for expected, path in enumerate(names, 1):
            try:
                if not GENERATION_NAME.fullmatch(path.name) or path.name != f"{expected:012d}.json":
                    raise CheckpointCorruption("missing or unordered immutable generation")
                envelope = _read_json(path)
                self._validate_envelope(envelope, expected, previous)
                if envelope.get("encoding")==journal.CODEC:
                    base=history[-1]['state_sha256'] if history else None
                    try:
                        state=journal.read(self,envelope['state'],state,base)
                        # Every block and predecessor is verified. Also rehash the expanded
                        # state at each anchor, at the head and on exhaustive verification.
                        if exhaustive or expected==len(names) or envelope['state']['snapshot']:
                            if fingerprint(state)!=envelope['state_sha256']:
                                raise CheckpointCorruption('journal reconstructed state drift')
                    except (OSError,TypeError,ValueError,KeyError,IndexError,zlib.error,OverflowError,RecursionError) as exc:
                        raise CheckpointCorruption("invalid journal history: "+str(exc)) from exc
                else:
                    state=envelope["state"]
                history.append(self._receipt(envelope))
                if expected == 1:
                    first_state = deepcopy(state)
                previous = envelope["chain_sha256"]
            except (CheckpointError, FileNotFoundError) as exc:
                hard = True
                issues.append({"code": "invalid_generation", "path": path.name, "detail": str(exc)})
                break
        if history:
            try:
                self._read_pointer(self.first_path, history[0], "first")
            except FileNotFoundError:
                issues.append({"code": "first_anchor_missing", "path": self.first_path.name})
            except CheckpointError as exc:
                hard = True
                issues.append({"code": "invalid_first_anchor", "detail": str(exc)})
            try:
                self._read_pointer(self.current_path, history[-1], "current")
            except FileNotFoundError:
                issues.append({"code": "current_pointer_missing", "path": self.current_path.name})
            except CheckpointError as exc:
                issues.append({"code": "current_pointer_not_head", "detail": str(exc)})
        elif self.current_path.exists() or self.first_path.exists():
            hard = True
            issues.append({"code": "anchor_without_verified_history"})
        status = "corrupt_history" if hard else "recovery_required" if issues else "verified" if history else "empty"
        outstanding = _outstanding(state)
        result = {"format": FORMAT, "status": status, "state": deepcopy(state),
                  "receipt": deepcopy(history[-1]) if history else None,
                  "verified_generations": len(history), "history": history, "issues": issues,
                  "outstanding_work": outstanding, "automatic_replay_allowed": False,
                  "safe_to_resume": status == "verified" and not outstanding,
                  "current_repaired": False,
                  "durability": {"file_fsync": True, "directory_fsync": self.directory_fsync_supported}}
        self._cache = {"report": deepcopy(result), "first_state": first_state, "signatures": self._signatures()}
        return result

    @staticmethod
    def _require_verified(report, *, allow_empty=False):
        if report["status"] == "corrupt_history":
            raise CheckpointCorruption("immutable checkpoint history failed; inspect recovery report")
        if report["status"] == "recovery_required":
            raise RecoveryRequired("verified history needs explicit current-pointer recovery")
        if report["status"] == "empty" and not allow_empty:
            raise FileNotFoundError("no checkpoint generation exists")

    def _fast_head(self):
        cached = self._cache
        if cached is not None and cached["signatures"] == self._signatures():
            report = cached["report"]
            if report["status"] == "verified":
                try:
                    self._read_pointer(self.current_path, report["receipt"], "current")
                    self._read_pointer(self.first_path, report["history"][0], "first")
                except (CheckpointError, FileNotFoundError):
                    return self._scan()
                return report
            if report["status"] == "empty" and not self.current_path.exists() and not self.first_path.exists():
                return report
        return self._scan()

    def commit(self, state, reason, *, expected_generation=None):
        """Durably append exact state; a return receipt means its pointer fsynced."""
        if not isinstance(state, dict) or not isinstance(reason, str) or not reason.strip():
            raise ValueError("JSON object state and nonempty reason required")
        state = _copy_json(state)
        with self.lock():
            observed = self._cache["report"]["receipt"] if self._cache else None
            report = self._fast_head()
            self._require_verified(report, allow_empty=True)
            if observed and observed != report.get("receipt"):
                raise RecoveryRequired("checkpoint changed before append")
            from . import verified_head as vh
            anchored = vh.check_tip(self, report)
            prior = report["receipt"]
            old_generation = prior["generation"] if prior else 0
            if expected_generation is not None and (type(expected_generation) is not int or expected_generation != old_generation):
                raise RecoveryRequired("stale expected checkpoint generation")
            generation = old_generation + 1
            envelope = {"format": FORMAT, "generation": generation, "created_at": _now(), "reason": reason,
                        "previous_chain_sha256": prior["chain_sha256"] if prior else None,
                        "state_sha256": fingerprint(state), "state": state}
            if state.get('schema_version')=='market-research-1.10-v1' and state.get('plan',{}).get('execution_contract'):
                previous=prior['state_sha256'] if prior else None
                if prior and prior.get('encoding')!=journal.CODEC:
                    raise RecoveryRequired('legacy history is read-only, create an independently authorized workspace')
                if prior and previous==envelope['state_sha256'] and reason!='audit_compaction':
                    return deepcopy(prior)
                envelope['encoding']=journal.CODEC
                envelope['state']=journal.encode(self,state,report['state'],previous,generation,reason=='audit_compaction')
            elif prior and prior.get('encoding')==journal.CODEC:
                raise RecoveryRequired('cannot switch journal authority')
            windows = vh.validate_delta(self, report['state'], state, reason) if anchored else None
            if reason == 'native_reserved':
                self._dispatch_parent = report['state']
            envelope["chain_sha256"] = fingerprint(envelope)
            receipt = self._receipt(envelope)
            self._immutable(self.generation_path(generation), _bytes(envelope),
                            before="snapshot_fsynced", after="snapshot_published", details={"generation": generation})
            if generation == 1:
                self._immutable(self.first_path, _bytes(self._pointer(receipt, "first")))
                self._event("first_published", generation=1)
            self._replace(self.current_path, _bytes(self._pointer(receipt)),
                          before="before_current_replace", after="current_replaced", details={"generation": generation})
            history = report["history"] + [receipt]
            outstanding = _outstanding(state)
            updated = {**report, "status": "verified", "state": state, "receipt": receipt,
                       "verified_generations": generation, "history": history, "issues": [],
                       "outstanding_work": outstanding, "safe_to_resume": not outstanding,
                       "current_repaired": False}
            self._cache = {"report": updated, "first_state": deepcopy(state) if generation == 1 else self._cache["first_state"],
                           "signatures": self._signatures()}
            if anchored:
                vh.publish(self, windows)
            return deepcopy(receipt)

    def compact(self, *, expected_chain, confirmed=False):
        """Add a verified replay anchor. Preserve all original events and charges."""
        if confirmed is not True:
            raise RecoveryRequired('explicit compaction consent required')
        with self.lock():
            before=self._scan(exhaustive=True)
            self._require_verified(before)
            head=before['receipt']
            if head['chain_sha256']!=expected_chain or head.get('encoding')!=journal.CODEC or before['outstanding_work']:
                raise RecoveryRequired('stale, legacy or outstanding generation')
            receipt=self.commit(before['state'],'audit_compaction',expected_generation=head['generation'])
            after=self._scan(exhaustive=True)
            self._require_verified(after)
            if after['receipt']!=receipt or after['state']!=before['state']:
                raise CheckpointCorruption('compaction changed data')
            return receipt

    def load(self):
        """Verify all immutable generations and the current anchor before read."""
        with self.lock():
            report = self._scan()
            self._require_verified(report)
            from .verified_head import check_tip
            check_tip(self, report)
            return deepcopy(report["state"])

    def recover(self, *, repair_current=False):
        """Inspect verified prefix; optionally repair only fully valid history.

        A corrupt tail is never deleted, overwritten or made executable by
        rolling back to its prefix. Its last good state is inspection-only.
        """
        with self.lock():
            report = self._scan()
            from .verified_head import pin
            trusted = pin(self)
            if trusted and trusted['head'] not in report['history']:
                raise RecoveryRequired('detached or rolled back history')
            if repair_current and report["status"] == "corrupt_history":
                raise CheckpointCorruption("corrupt history cannot be automatically rolled back")
            if repair_current and report["status"] == "recovery_required":
                prior_issues = deepcopy(report["issues"])
                if not self.first_path.exists():
                    self._immutable(self.first_path, _bytes(self._pointer(report["history"][0], "first")))
                self._replace(self.current_path, _bytes(self._pointer(report["receipt"])))
                report = self._scan()
                self._require_verified(report)
                report["current_repaired"] = True
                report["recovery_issues"] = prior_issues
            if trusted and report['receipt'] != trusted['head']:
                report['safe_to_resume'] = False
                report['issues'].append({'code':'verified_index_rebuild_required'})
            return deepcopy(report)

    def history(self):
        with self.lock():
            report = self._scan()
            self._require_verified(report, allow_empty=True)
            return deepcopy(report["history"])

    def first_snapshot(self):
        with self.lock():
            report = self._scan()
            self._require_verified(report)
            return deepcopy(self._cache["first_state"])

    def export(self, output_path):
        """Write a verified, atomic convenience state projection outside store."""
        output = sio.checked(output_path)
        _safe_ancestors(output)
        if output == self.path or self.path in output.parents:
            raise ValueError("export cannot overwrite checkpoint internals")
        with self.lock():
            report = self._scan()
            self._require_verified(report)
            sio.mkdir(output.parent)
            payload = _bytes(report["state"])
            self._immutable(output, payload)
            return {"path": str(output), "sha256": hashlib.sha256(payload).hexdigest(),
                    "checkpoint": deepcopy(report["receipt"]), "authoritative": False}

    @staticmethod
    def _artifact_name(name):
        if (not isinstance(name, str) or not name or name in (".", "..", "manifest.json") or
                "/" in name or "\\" in name or ":" in name or any(ord(c) < 32 for c in name) or
                Path(name).name != name):
            raise ValueError("safe artifact basename required; manifest.json is reserved")
        return name

    def commit_artifacts(self, artifacts, *, reason="report", expected_state_sha256=None):
        """Publish an immutable complete bundle, then atomically switch its pointer.

        Until the final pointer is durable, the previous complete report bundle
        remains authoritative. Its manifest records every byte hash and the exact
        state generation/chain; a later checkpoint makes that report visibly stale.
        """
        if not isinstance(artifacts, dict) or not artifacts or not isinstance(reason, str) or not reason.strip():
            raise ValueError("nonempty artifact mapping and reason required")
        payloads = {}
        for name, value in artifacts.items():
            self._artifact_name(name)
            if not isinstance(value, (str, bytes)):
                raise ValueError("artifact content must be text or bytes")
            payloads[name] = value.encode("utf-8") if isinstance(value, str) else value
        with self.lock():
            report = self._fast_head()
            self._require_verified(report)
            receipt = report["receipt"]
            if expected_state_sha256 is not None and expected_state_sha256 != receipt["state_sha256"]:
                raise RecoveryRequired("report state binding is stale")
            from . import artifact_blocks as blocks, verified_head, __version__, BUILD
            verified_head.check_tip(self,report)
            packed = receipt.get("encoding")==journal.CODEC
            identifier = f"b{receipt['generation']:012d}-" + uuid.uuid4().hex
            staging = self.artifacts_path / (".pending-" + uuid.uuid4().hex)
            final = self.artifacts_path / identifier
            sio.mkdir(staging,exclusive=True)
            records = {}
            try:
                for name in sorted(payloads):
                    payload = payloads[name]
                    if packed:
                        records[name] = blocks.put(self,payload)
                    else:
                        self._immutable(staging / name, payload)
                        records[name] = {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
                    self._event("artifact_file_fsynced", name=name, bundle_id=identifier)
                manifest = {"format": ARTIFACT_FORMAT, "bundle_id": identifier, "created_at": _now(),
                            "reason": reason, "checkpoint": deepcopy(receipt), "files": records}
                if packed:
                    manifest.update(storage=blocks.FORMAT, renderer=[__version__,BUILD])
                manifest["manifest_sha256"] = fingerprint(manifest)
                self._immutable(staging / "manifest.json", _bytes(manifest))
                self._sync_dir(staging)
                if final.exists():
                    raise CheckpointCorruption("immutable report bundle already exists")
                sio.move_bundle(staging,final)
                self._sync_dir(self.artifacts_path)
                self._event("artifact_bundle_published", bundle_id=identifier)
                # A changed generation cannot become the current report.
                self._read_pointer(self.current_path,receipt,"current")
                verified_head.check_tip(self, report)
                pointer = {"format": ARTIFACT_FORMAT, "bundle_id": identifier,
                           "manifest_sha256": manifest["manifest_sha256"]}
                pointer["pointer_sha256"] = fingerprint(pointer)
                self._replace(self.artifact_current_path, _bytes(pointer), before="before_artifact_current_replace",
                              after="artifact_current_replaced", details={"bundle_id": identifier})
                return deepcopy(manifest)
            finally:
                if staging.exists():
                    sio.discard(staging)

    def verify_artifacts(self, *, bundle_id=None, require_current=True):
        with self.lock():
            report = self._scan()
            self._require_verified(report)
            from . import artifact_blocks as blocks, verified_head
            verified_head.check_tip(self,report)
            pointer = None
            if bundle_id is None:
                pointer = _read_json(self.artifact_current_path)
                _checked_hash(pointer, "pointer_sha256")
                if pointer.get("format") != ARTIFACT_FORMAT:
                    raise CheckpointCorruption("invalid artifact pointer format")
                bundle_id = pointer.get("bundle_id")
            if not isinstance(bundle_id, str) or not BUNDLE_NAME.fullmatch(bundle_id):
                raise CheckpointCorruption("invalid artifact bundle identity")
            bundle = self.artifacts_path / bundle_id
            if bundle.is_symlink() or not bundle.is_dir():
                raise CheckpointCorruption("artifact bundle missing or unsafe")
            manifest = _read_json(bundle / "manifest.json")
            _checked_hash(manifest, "manifest_sha256")
            if (manifest.get("format") != ARTIFACT_FORMAT or manifest.get("bundle_id") != bundle_id or
                    not isinstance(manifest.get("files"), dict) or not manifest["files"]):
                raise CheckpointCorruption("invalid artifact manifest")
            if pointer is not None and pointer.get("manifest_sha256") != manifest["manifest_sha256"]:
                raise CheckpointCorruption("artifact pointer checksum binding mismatch")
            checkpoint = manifest.get("checkpoint")
            if checkpoint not in report["history"]:
                raise CheckpointCorruption("artifact checkpoint not in verified history")
            current_matches = checkpoint == report["receipt"]
            if require_current and not current_matches:
                raise RecoveryRequired("artifact bundle belongs to an earlier checkpoint")
            if manifest.get("storage") not in (None,blocks.FORMAT):
                raise CheckpointCorruption("unknown artifact format")
            packed=manifest.get("storage")==blocks.FORMAT
            names=set() if packed else set(manifest["files"])
            if {p.name for p in bundle.iterdir()} != names | {"manifest.json"}:
                raise CheckpointCorruption("artifact inventory differs from manifest")
            for name, expected in manifest["files"].items():
                self._artifact_name(name)
                if packed:
                    blocks.read(self,expected)
                    continue
                path = bundle / name
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise CheckpointCorruption("unsafe artifact file")
                payload = path.read_bytes()
                if expected != {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}:
                    raise CheckpointCorruption("artifact bytes differ: " + name)
            return {**deepcopy(manifest), "current_state_matches": current_matches}

    def artifact_bytes(self, manifest, name):
        """Read a verified manifest entry, including unmodified v1 bundles."""
        from . import artifact_blocks as blocks
        self._artifact_name(name)
        record = manifest["files"][name]
        if manifest.get("storage")==blocks.FORMAT:
            return blocks.read(self,record)
        if not BUNDLE_NAME.fullmatch(manifest["bundle_id"]):
            raise CheckpointCorruption("invalid bundle id")
        payload = sio.checked(self.artifacts_path / manifest['bundle_id'] / name).read_bytes()
        if hashlib.sha256(payload).hexdigest()!=record['sha256']:
            raise CheckpointCorruption('artifact drift')
        return payload

    def artifact_path(self, name, *, bundle_id=None, require_current=True):
        self._artifact_name(name)
        manifest = self.verify_artifacts(bundle_id=bundle_id, require_current=require_current)
        if name not in manifest["files"]:
            raise FileNotFoundError("artifact is not present in the verified bundle")
        if "storage" not in manifest:
            return self.artifacts_path / manifest["bundle_id"] / name
        path=sio.checked(self.path/"materialized"/manifest["bundle_id"]/name)
        data=self.artifact_bytes(manifest,name)
        with self.lock():
            if require_current:
                self._read_pointer(self.current_path,manifest["checkpoint"],"current")
            if not path.exists():
                sio.mkdir(path.parent)
                self._immutable(path,data)
            if path.read_bytes()!=data:
                raise CheckpointCorruption("exported artifact drift")
        return path


def store(directory, fault_hook=None):
    """Small factory used by the schema-5 coordinator."""
    return DurableCheckpointStore(directory, fault_hook=fault_hook)
