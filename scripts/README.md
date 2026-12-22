# Scripts

- **test-local-validation.sh**: Executa els tests aïllats dels scripts, igual que CI.
- **setup-local-validation.sh**: Prepara les eines del virtualenv ERP i els hooks Git.
- **check_local_env.py**: Diagnòstic explícit d'eines i imports, sense instal·lar res.
- **start-local-services.sh**: Arrenca els serveis compartits i espera que responguin,
  també des de worktrees. Vegeu [validació local](../docs/guides/local-validation.md).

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

Per fer la correcció puntual amb `--apply`, el servidor ERP ha de tenir carregat
el codi de `som_account_invoice_pending` que incorpora
`move_enterprise_bosocial_to_default`. El script exporta el CSV abans de demanar
el canvi. Si alguna de les pòlisses seleccionades ja no compleix el criteri o si
l’ERP no pot bloquejar totes les files del lot, no s’aplica cap canvi del lot.
