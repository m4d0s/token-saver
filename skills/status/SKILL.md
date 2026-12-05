---
description: Показать настройки TokenSaver и состояние его алгоритмов для текущего проекта
disable-model-invocation: true
allowed-tools: Bash(python3:*), Bash(python:*)
---

Настройки TokenSaver для текущего проекта:

```
!`python3 "${CLAUDE_PLUGIN_ROOT}/hooks/tokensaver.py" status || python "${CLAUDE_PLUGIN_ROOT}/hooks/tokensaver.py" status`
```

Покажи пользователю этот вывод как есть, в блоке кода, и кратко объясни простыми словами, что значат
ключевые строки (enabled, profile, threshold_chars). Не запускай других команд. Настройки меняются
в файле `.tokensaver.json` в корне проекта или в `~/.tokensaver/config.json`.
