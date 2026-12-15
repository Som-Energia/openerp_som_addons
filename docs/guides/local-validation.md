# Validació local

## Preparar les dependències ERP compartides

Crear o obrir una branca o un worktree no sincronitza les dependències. Des
del checkout o worktree seleccionat, fes aquest pas explícit abans de la
primera execució o validació que necessiti l'entorn ERP compartit:

```bash
PYENV_VERSION=erp scripts/sync-workspace-repositories.sh
```

La [skill `erp-workspace-sync`](../../.agents/skills/erp-workspace-sync/SKILL.md)
descriu el perfil de CI, les excepcions de branca i les proteccions. Amb
`--dry-run` només obtens un pla local: sense consultar els remots no es comprova
si hi ha els tags o branques requerits, si hi ha divergència ni si la
sincronització podrà acabar correctament. El wrapper de tests no sincronitza
les dependències. Omet aquest pas per a validacions que no les necessitin, com
els tests aïllats dels scripts.

## Serveis compartits

Des de qualsevol checkout o worktree d'addons:

```bash
scripts/start-local-services.sh
```

El helper resol el checkout principal amb Git i usa el seu
`docker-compose.yaml`, directori de projecte i nom de projecte normalitzat com
fa Compose: minúscules, només caràcters `a-z0-9_-` i sense guions o guions
baixos inicials. Si el resultat és buit, falla abans de cridar Docker. Ignora els
valors heretats de `COMPOSE_FILE` i `COMPOSE_PROJECT_NAME`; així un worktree no
crea una segona pila sobre els mateixos ports. Reutilitza els contenidors i el
volum PostgreSQL existents: no elimina contenidors ni volums.

Després d'arrencar els tres serveis, espera `pg_isready`, el ping de MongoDB i
el ping de Redis dins dels contenidors. El límit d'espera conjunt és de 120
segons; es pot canviar amb `OPENERP_LOCAL_SERVICES_TIMEOUT`. Cada comprovació
queda limitada al temps restant amb GNU `timeout`, amb un segon addicional per
forçar-ne la terminació si ignora SIGTERM. Quan s'esgota el pressupost, no
s'inicia cap altra comprovació ni comanda Docker de diagnòstic que pugui quedar
bloquejada. Un error d'arrencada o un timeout retorna un codi no zero abans
d'iniciar els tests. El helper requereix GNU coreutils (`timeout`); el límit
d'espera dels serveis comença després de `docker compose up`.

Si una pila antiga d'un worktree ocupa els ports, identifica'n primer el
propietari. El helper no atura serveis aliens ni elimina volums per alliberar-los.

## Preparar les eines locals

Amb el virtualenv ERP Python 2.7 activat i el workspace base ja instal·lat:

```bash
PYENV_VERSION=erp scripts/setup-local-validation.sh
```

El setup es pot repetir: instal·la les versions de
`requirements-local-validation.txt`, registra `somenergia-generationkwh` en
editable sense actualitzar-ne les dependències, comprova els imports i instal·la
els hooks Git amb els seus entorns. Els hooks són compartits pels worktrees del
mateix repositori. No clona repositoris, no sincronitza branques i no modifica el
Python del sistema. Les versions dels hooks continuen a `.pre-commit-config.yaml`.
El workflow de pre-commit usa el mateix fitxer de versions d'eines.

Si falta una dependència base de l'ERP, el setup falla i la identifica; cal
preparar l'entorn ERP abans de repetir-lo. No executis el bootstrap de CI damunt
d'un workspace existent: està pensat per clonar un entorn nou.

Per comprovar l'entorn sense instal·lar res:

```bash
PYENV_VERSION=erp python scripts/check_local_env.py
```

La comprovació mostra l'intèrpret i els camins dels imports de les eines,
Destral i `generationkwh.investmentmodel`. És un diagnòstic explícit, executat
també pel setup; qualsevol error retorna un codi no zero. L'import de
`investmentmodel` comprova que el paquet sigui accessible, no que funcionin
totes les seves dependències ni els addons que l'utilitzen.

`run-tests.sh` delega directament a Destral: executar tests o consultar `--help`
no requereix les eines de lint ni dependències d'addons aliens al test.
Els bootstraps aturen el procés si falla la instal·lació de `generationkwh`,
sense repetir aquest diagnòstic. Els tests dels addons validen l'ús real de les
dependències.

El setup fixa la cadena d'eines de Python 2.7. Per a proves locals amb Python 3,
cal proveir eines compatibles al seu virtualenv: el checker comprova els imports
però no força les versions de Python 2. `--tools-only` omet els imports ERP i
permet comprovar les eines sense workspace.

Si un entorn de hooks de la cache està corrupte (per exemple, hi falta
`typing`), `pre-commit clean` permet regenerar-lo després de revisar l'error.
No s'eliminen caches ni s'instal·len paquets automàticament durant els tests.

## Tests dels scripts

Executa la mateixa comanda que el workflow `Local validation scripts`:

```bash
scripts/test-local-validation.sh
```

Comprova la sintaxi Bash i executa tots els `scripts/tests/*-test.sh`, inclosos
els tests existents dels locks, els manifests, la restauració dels enllaços i la
sincronització de dependències. El workflow s'activa a les PR que modifiquen
scripts o el perfil del workspace, i també es pot executar manualment.

Els tests usen fixtures temporals i dobles de les comandes externes. Només
necessiten Bash, Git, flock i Python 3; no necessiten l'ERP, Docker ni
credencials. `TEST_PYTHON` permet repetir els tests Python amb un altre
intèrpret, per exemple el del virtualenv ERP.

### Generador de migracions

El runner inclou els tests de `scripts/create_migration_script.py`. Es poden
executar separadament amb Python 3 o amb el virtualenv ERP Python 2.7:

```bash
scripts/tests/create-migration-script-test.sh
PYENV_VERSION=erp TEST_PYTHON=python scripts/tests/create-migration-script-test.sh
```

Només fan servir la llibreria estàndard i repositoris Git temporals. Comproven
que els XML i CSV modificats es carreguin en l'ordre de `__terp__.py`, que
`--dry-run` mostri el mateix ordre i que els recursos sense ordre conegut
produeixin un error sense crear ni sobreescriure migracions. No executen
l'ERP ni validen l'actualització d'un addon real.

Els tests Destral continuen passant obligatòriament per
`scripts/run-tests-worktree.sh` quan es treballa des d'un worktree; vegeu la
skill [erp-test](../../.agents/skills/erp-test/SKILL.md).
