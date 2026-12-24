# Version 1.5.0 | Release quality and limitations

This first public preview adds a thirteen-section report-quality receipt, checks for inconsistent acceptance criteria, traceable review targets and safeguards preserving uncertainty. The internal engineering regression suite passed all 335 automated tests. The public skill and engine are distributed without internal test datasets, historical dossiers or private research.

Technical offline acceptance passed. Overall acceptance remains partial: limited evidence coverage, independent semantic evaluation and human gold labels still require further work. Passing software tests is not proof of semantic accuracy, current source access, market success or production readiness. The public release includes synthetic usage examples, not real user records or private testing artifacts.

**Patch 1.5.1:** non-UTF-8 stdout now automatically receives ASCII-escaped valid JSON, which decodes to the same Unicode strings. UTF-8 output and file exports are unchanged.
