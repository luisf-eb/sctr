# Simulador UDP — Módulos 2 e 3 (`m6-simulator`)

Pacote Python (100% biblioteca padrão) que emula os Módulos 2 (Proteção) e 3 (IHM) para validação isolada do Módulo 6 nos ensaios `T-01` a `T-09`.

## Uso rápido

```powershell
Copy-Item config.example.json config.local.json
uv sync
uv run sim --help
uv run sim interactive
```

Para documentação completa do repositório e contratos de comunicação, consulte [`../README.md`](../README.md).
