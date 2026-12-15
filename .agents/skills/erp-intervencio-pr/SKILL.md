---
name: erp-intervencio-pr
description: "Localitza la issue activa d’intervenció setmanal de l’ERP de Som Energia i afegeix una PR al bloc del seu repositori quan l’usuari ho demana. No s’aplica a crear issues o PRs ni a planificar desplegaments."
---

# Afegir una PR a la intervenció setmanal de l’ERP

## Identifica la issue i el bloc

- Fes servir `gh` autenticat. Consulta la data local i la setmana ISO (`date '+%F %G-W%V %Z'`). Obté de la PR el repositori, l’URL canònica, el títol i l’estat (`gh pr view <URL> --json url,title,state,body`).
- Cerca les issues d’intervenció a `Som-Energia/erp` (`gh issue list -R Som-Energia/erp --state all --search 'intervenció in:title' --limit 20 --json number,title,state,url,createdAt,updatedAt`). Contrasta la marca `Sxx`, les dates i l’estat amb les intervencions recents. La data programada del títol pot caure la setmana següent: no descartis una issue només per això, ni triïs només per ordre d’actualització. Una issue anterior tancada no és la llista activa.
- Llegeix el cos amb `gh api repos/Som-Energia/erp/issues/<número>`. El bloc l’ha d’identificar la capçalera i el contingut: per exemple, `# openerp_som_addons` agrupa enllaços a PRs de `Som-Energia/openerp_som_addons`, encara que la PR canviï un mòdul concret.
- Si la issue o el bloc no són inequívocs, no editis; retorna els candidats amb els enllaços i el motiu del dubte. Si la PR ja s’hi referencia (URL o referència equivalent) en qualsevol punt del cos, no la dupliquis ni la moguis: indica on és.

## Edita i verifica

- Només si l’usuari ha demanat l’edició, torna a llegir la issue abans d’escriure i verifica que segueix oberta. Si el cos ha canviat, torna a comprovar el bloc i els duplicats. Afegeix una sola línia amb l’URL canònica imitant el format i l’ordre locals (habitualment `- [ ] <URL>` al costat de les PR pendents). No marquis caselles ni afegeixis notes de revisió o de desplegament que no s’hagin demanat.
- Envia només el camp `body` amb `gh api --method PATCH repos/Som-Energia/erp/issues/<número> --input -` i un objecte JSON `{"body": ...}`. Parteix del cos que acabes de llegir i conserva la resta exactament. No canviïs altres camps de la issue, la PR ni el checkout.
- Rellegeix la issue. Comprova que l’únic canvi al cos és la línia esperada, que l’enllaç surt un sol cop al bloc correcte i que el títol i l’estat no han canviat. Retorna l’enllaç de la issue, el bloc modificat i una justificació breu de la tria (setmana/data i contingut del bloc).
