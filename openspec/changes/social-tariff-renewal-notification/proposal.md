# Proposta: retorn a la tarifa anterior i avís d'activació social

## Estat i abast

Proposta pendent de revisió funcional i disseny tècnic. Aquest lliurament és
exclusivament documental: no modifica contractes, models, XML ni correus.

Mòdul principal afectat en la implementació: `som_tarifa_social`. Cal revisar
la integració amb `giscedata.polissa`, el procés de renovació de `polissa_base`
i `poweremail`, i la compatibilitat amb els consumidors de `www_som`.

El mòdul `som_tarifa_social` encara no és a la base `origin/main` d'aquesta
proposta. La referència analitzada és el commit
`41d322c1cf3909dd7bc8261108b5fa95ed44d6ec` de la branca de treball social.
La implementació requerirà integrar-ne la versió acordada i revalidar el flux.
Aquesta proposta no incorpora ni dona per aprovats aquells canvis.

## Motivació

En entrar a tarifa social, el contracte ha de conservar com a tarifa de
renovació la llista de preus que tenia abans del canvi, amb aplicació al cap
d'un any. L'activació efectiva de la tarifa social també ha de generar un
correu informatiu.

En el codi de referència:

- El wizard de canvi crea una modificació contractual pendent per a l'endemà.
- `aplicar_modificacio` aplica els valors i sincronitza la categoria social.
- `renovar` invoca el wizard de retorn a tarifa regular quan venç la
  modificació social; el destí es resol pel mapping de tarifes, no per una
  còpia de la tarifa anterior de cada contracte.
- Hi ha una plantilla `social_email` i un botó manual `send_social_mail`;
  crear el canvi no implica enviar automàticament el correu en activar-lo.

## Comportament proposat

### 1. Guardar la tarifa anterior i programar-ne el retorn

En sol·licitar l'entrada a tarifa social:

1. Capturar la llista de preus vigent abans que el wizard escrigui la tarifa
   social sobre la pòlissa. No llegir-la després del canvi ni deduir-la amb
   el mapping social/regular.
2. Conservar aquesta dada de manera persistent i vinculada al canvi social,
   de manera que cancel·lar una modificació pendent no deixi una renovació
   incorrecta al contracte.
3. Configurar la tarifa de renovació amb aquella mateixa llista de preus i
   la data de retorn amb l'aniversari de l'inici efectiu de la tarifa social.
   Reutilitzar els camps estàndard de renovació si el seu significat i el
   seu procés d'aplicació ho permeten; identificar-los abans de dissenyar
   camps nous.
4. Fer efectiva la configuració en activar el canvi, mantenint coherent la
   informació que es mostra mentre és pendent.

Es proposa interpretar «un any» com un any natural de calendari, no 365 dies:
inici social el 15/07/2026, retorn el 15/07/2027; inici el 29/02/2028,
retorn el 28/02/2029. La modificació social finalitzaria el dia anterior al
retorn. Aquesta regla d'any de traspàs queda pendent de confirmació funcional.

No tornar a capturar la tarifa ni moure l'aniversari en reintents,
reactivacions de la mateixa modificació o canvis social → social que no
representin una nova concessió. Una nova entrada real, després de sortir de
la tarifa social, sí que captura la tarifa vigent en aquell moment.

Si ja hi ha una renovació programada, es proposa detectar el conflicte i
impedir la programació silenciosa fins que es resolgui explícitament.
No perdre dades de renovació prèvies sense avisar.

### 2. Aplicar el retorn sense dos mecanismes competidors

Revisar el consumidor dels camps de renovació i el `renovar` específic del
mòdul. Hi ha d'haver una única via que apliqui la tarifa guardada a la data
acordada, sense dues modificacions pendents ni un dia social addicional
introduït sistemàticament pel wizard de canvi manual.

En concret, el wizard actual programa el canvi per a l'endemà de l'execució;
no es pot assumir que això equival a l'aniversari. Cal ajustar o reutilitzar
el flux estàndard perquè la data contractual sigui la prevista, incloses
execucions endarrerides del cron, amb continuïtat entre modificacions i
sense esperar una factura per activar el retorn.

Si la tarifa guardada ja no és aplicable al contracte, registrar una incidència
accionable i no substituir-la silenciosament per una altra. Cal validar
compatibilitat territorial i del mode de facturació en programar i aplicar.
Una sortida anticipada ha de cancel·lar o consumir la programació social
sense esborrar una altra renovació aliena.

### 3. Generar el correu en l'activació efectiva

Centralitzar la notificació en el pas que confirma l'entrada efectiva a tarifa
social, compartint la generació de la plantilla `social_email` amb el wizard.
No dependre d'un wizard transitori per conservar l'estat de notificació.

- Crear una notificació només en una entrada real a tarifa social.
- No enviar-la quan el canvi només està pendent, es cancel·la, es torna a
  aplicar la mateixa modificació o el canvi és social → social.
- Evitar duplicats amb un registre persistent vinculat a l'entrada social;
  la comprovació ha de resistir també execucions concurrents.
- Crear el correu a la cua dins la mateixa transacció que l'activació i
  deixar-ne l'enviament al sistema de correu després del commit. Verificar
  expressament el comportament de `generate_mail_sync`: no confondre el
  seu nom amb una garantia que només genera cua.
- Si falla l'enviament extern, conservar la tarifa activada i permetre el
  reintent del mateix correu. Si falla la creació de la cua, no confirmar
  una activació sense notificació registrada: rollback i incidència visible.
- Revisar el botó manual: abans de l'activació no ha d'enviar el mateix avís;
  després ha d'indicar que ja està generat. Un reenviament explícit, si es
  manté, ha de ser diferenciat i traçable.

La plantilla existent es reutilitzarà només després de revisar-ne el contingut,
els destinataris i els adjunts. No es dona per vàlid un text provisional.
L'automatització del correu de sortida no forma part d'aquesta proposta.

## Criteris d'acceptació

1. Donat un contracte amb tarifa A, en activar una entrada social es conserva
   A com a tarifa de renovació, encara que el mapping regular apunti a B.
2. Un canvi programat no envia l'avís d'activació abans de ser efectiu;
   cancel·lar-lo no altera la renovació efectiva anterior.
3. El retorn és a l'aniversari de l'inici social, amb final social el dia
   anterior, tant en anys normals com de traspàs.
4. La renovació aplica la tarifa guardada una sola vegada, sense dependre de
   facturació ni crear modificacions duplicades en reintents.
5. Una execució endarrerida manté les dates contractuals acordades i no
   produeix buits entre modificacions; el tractament dels períodes ja
   facturats s'ha de concretar abans d'implementar aquest cas.
6. L'entrada efectiva genera una notificació; reaplicar la modificació,
   executar-la concurrentment o usar el botó manual no la duplica.
7. Una fallada de transport permet reintentar el correu sense repetir el canvi
   contractual; un rollback d'activació no deixa un correu enviable orfe.
8. Les renovacions no socials i la sincronització de categories mantenen el
   comportament existent.

## Pla d'implementació i validació

1. Identificar els camps estàndard, el seu consumidor, els hooks d'activació
   i la semàntica transaccional de Poweremail. Tancar les decisions pendents.
2. Escriure primer tests Destral per a captura de la tarifa anterior,
   dates, cancel·lació, renovació preexistent i retorn programat.
3. Implementar la persistència i integrar una única via de retorn, amb
   proves per a tarifes indexades/períodes i territoris compatibles.
4. Escriure proves de notificació, rollback, concurrència i reintent;
   implementar generació en cua i protecció contra duplicats.
5. Revisar la plantilla i el botó manual; actualitzar la documentació i
   avaluar migració seguint la skill `erp-migration` abans de tocar models/XML.
6. Executar els tests afectats amb `scripts/run-tests-worktree.sh`, serveis
   locals i entorn ERP preparats, i passar lint/pre-commit.

## Dades existents i desplegament

No aplicar retrospectivament dates ni enviar correus massius per defecte.
Preparar un inventari de contractes socials existents, amb tarifa anterior
recuperable de l'històric, data d'inici i possibles renovacions en conflicte.
Una regularització posterior haurà de ser explícita, idempotent, revisada
amb una simulació i sense correus retroactius automàtics. Els casos ambigus
s'han de llistar per revisar-los, no inferir-los silenciosament.

Abans de desplegar codi, validar en una còpia de la base de dades i fer còpia
de seguretat. Activar l'automatització després de validar la plantilla i els
casos representatius.

## Riscos i rollback

Els principals riscos són sobreescriure renovacions prèvies, duplicar canvis
contractuals, desplaçar dates i enviar correus duplicats o abans del commit.

Davant una incidència, aturar de manera controlada la nova automatització i
els correus pendents afectats, i revertir el codi. Conservar la traça de les
tarifes capturades i les notificacions; no revertir indiscriminadament les
modificacions ja aplicades ni reenviar correus. Qualsevol correcció de dades
requereix inventari i pla específic. Un correu ja enviat no es pot desfer.
Aquesta proposta documental, per si sola, només requereix revertir el commit.

## Decisions a confirmar abans d'implementar

- Aprovar la regla d'aniversari i el 28 de febrer per a entrades el 29/02.
- Aprovar la detecció explícita de conflictes amb renovacions ja programades.
- Acordar la política d'execucions tardanes amb períodes ja facturats.
- Validar contingut, destinataris i adjunts de l'avís d'activació.
- Confirmar la regularització separada dels contractes ja socials i la
  política proposada de cua, fallades i reintents.
