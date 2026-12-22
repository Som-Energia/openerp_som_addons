# Scripts

- **download_esios_files.py**: Download files of esios webservice using Connection Kit [Descarregar fitxers ESIOS](https://wikijs.somenergia.coop/e/ca/erp-team/descarregar-fitxers-esios)

## Healthcheck de pòlisses Bo Social amb CIF d’empresa

Comanda per programar un cop al dia amb l’entorn i la configuració ERPpeek habituals:

```bash
python scripts/count_bosocial_enterprise_policies.py --healthcheck
```

Surt amb `0` si no troba cap pòlissa amb procés Bo Social i CIF d’empresa vàlid,
i amb `1` si en troba com a mínim una. Una fallada de connexió o consulta també
fa fallar el check. El mode només mostra recomptes: no genera CSV, no modifica
l’ERP i no es pot combinar amb `--apply`. Configureu el monitor perquè alerti
amb qualsevol codi de sortida no zero.
