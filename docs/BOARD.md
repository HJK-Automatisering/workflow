# BOARD

Tilstandsrapport. Svarer på: **hvad er åbent, og hvad venter på mig.** Skal kunne skimmes på ti sekunder.

**Skrives af `architect`**, som er den eneste rolle der opretter opgaver, sætter statusser og triagerer rapporter. Opdateres før tråden lukkes. Ingen agent skriver her.

`status` skriver den ikke — den læser den, holder den op mod filerne, og siger til hvis den er skredet. **Er BOARD uenig med en fil, er filen rigtig.**

**Ingen prosa i tabellerne.** Ingen commit-hashes, filstier, datoer eller begrundelser. Begrundelser hører i `docs/decisions/log.md`.

## Rapporter klar til behandling

| Nr. | Rolle | Uafhentede punkter |
|---|---|---|

<En rapport står her indtil hvert af dens fund er blevet en opgave eller er
afvist i beslutningsloggen. Det er det eneste sted et fund kan forsvinde —
en rapport der har stået her i dagevis, er et fund på vej til at blive glemt.>

## Opgaver

| Nr. | Titel | Status | Kilde |
|---|---|---|---|
| task-0013 | Valideringen i scripts/validate.py, så den kan køres lokalt | planlagt | interview |
| task-0014 | env-fil-reglen: compose-filens mappe fra git, og selvtest af afgrænsningen | planlagt | interview |
| task-0012 | compose-lint: det eksterne netværk mail til mail-client | planlagt | interview |

<`Status` er `planlagt`, `i-gang` eller `afsluttet`. `Kilde` er `interview`
eller nummeret på den rapport opgaven kom af.>

## Kommende

| Emne |
|---|

<Den grove liste: hvad architect kan se der skal laves. **Ingen numre.**
Et emne får først et nummer når interviewet har gjort det udførbart —
ellers fyldes `docs/tasks/` med halve idéer.>

## Afsluttet

| Nr. | Titel | Udfald |
|---|---|---|
| task-0001 | Udrulning ved release-tag via deploy-update.yaml | bygget |
| task-0002 | README med caller-eksempel, release- og rollback-vejledning | bygget |
| task-0003 | README: stackens variabler substitueres, Portainer skriver ikke stack.env | bygget |
| task-0004 | Uforanderlige versionstags via protect_release_tags | bygget |
| task-0006 | deploy-update: flere services pr. kald og værn mod forkert image-navn | bygget |
| task-0005 | compose-lint: regler for compose-filer i pull requests og før udrulning | bygget |
| task-0007 | Afgræns env-fil-reglen til compose-filens mappe | bygget |
| task-0008 | Sårbarhedsscanning med trivy før push i docker-publish | bygget |
| task-0009 | compose-lint: stackens kontaktperson i labelen hjk.kontakt | bygget |
| task-0010 | deploy-update kan pushe som GitHub App | bygget |
| task-0011 | compose-lint: proxyens netværk hedder proxy | bygget |

<`Udfald` er `bygget` eller `afvist`. Flyt hertil når architect har vurderet
opgaven — ikke når udrulningen er sket; udrulning er ikke en status.
Slet ikke herfra; historikken er billig.>
