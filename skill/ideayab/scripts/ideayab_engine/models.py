"""Explicit, validated run contract. No implicit live collection."""
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any
SOURCE_LIMITS = {'bazaar': 1, 'bazaar-reviews': 5, 'myket': 1, 'basalam': 1, 'karlancer': 5, 'ponisha': 5, 'digikala-reviews': 5, 'digikala-questions': 5, 'khanoumi-reviews': 5}
IDENTIFIER = re.compile('[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\\Z')

def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()

@dataclass(frozen=True)
class Job:
    id: str
    source: str
    key: str
    pages: int = 1

    def __post_init__(self):
        if not isinstance(self.id, str) or not IDENTIFIER.fullmatch(self.id):
            raise ValueError('invalid job id')
        if self.source not in SOURCE_LIMITS:
            raise ValueError('unknown source')
        if not isinstance(self.key, str) or not self.key.strip() or len(self.key) > 200:
            raise ValueError('invalid source key')
        if type(self.pages) is not int or not 1 <= self.pages <= SOURCE_LIMITS[self.source]:
            raise ValueError('unsupported page count')

@dataclass(frozen=True)
class Plan:
    run_id: str
    market: str
    objective: str
    jobs: tuple[Job, ...]
    retry_delay: int = 30
    max_attempts: int = 2
    interval: int = 2

    def __post_init__(self):
        if not isinstance(self.run_id, str) or not IDENTIFIER.fullmatch(self.run_id):
            raise ValueError('invalid run_id')
        if self.market != 'IR':
            raise ValueError('these adapters are Iran-specific')
        if not isinstance(self.objective, str) or not self.objective.strip():
            raise ValueError('objective required')
        keys={(j.source,j.key) for j in self.jobs}
        if any(source=='bazaar' and ('bazaar-reviews',key) in keys for source,key in keys):
            raise ValueError('choose preview OR paginated Bazaar API for one package')
        if not 1 <= len(self.jobs) <= 20 or len({j.id for j in self.jobs}) != len(self.jobs):
            raise ValueError('unique 1..20 jobs required')
        if type(self.retry_delay) is not int or not 30 <= self.retry_delay <= 300:
            raise ValueError('retry_delay 30..300 seconds')
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 3:
            raise ValueError('max_attempts 1..3')
        if type(self.interval) is not int or not 2 <= self.interval <= 60:
            raise ValueError('interval 2..60 seconds')

    @classmethod
    def load(cls, data: dict):
        if data.get('schema_version') != 1:
            raise ValueError('manifest schema_version=1 required')
        return cls(run_id=data['run_id'], market=data['market'], objective=data['objective'], jobs=tuple((Job(**j) for j in data['jobs'])), retry_delay=data.get('retry_delay', 30), max_attempts=data.get('max_attempts', 2), interval=data.get('interval', 2))

    def as_dict(self):
        return dict(schema_version=1, run_id=self.run_id, market=self.market, objective=self.objective, jobs=[dict(id=j.id, source=j.source, key=j.key, pages=j.pages) for j in self.jobs], retry_delay=self.retry_delay, max_attempts=self.max_attempts, interval=self.interval)
