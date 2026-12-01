---
nummer: task-0013
titel: Valideringen i scripts/validate.py, så den kan køres lokalt
status: afsluttet
kilde: interview
oprettet: 2026-12-01
---

# task-0013 — Valideringen i scripts/validate.py, så den kan køres lokalt

## Hvad og hvorfor
Valideringens Python står i dag som tre indlejrede scripts i `validate.yaml`.
De kan kun køres i GitHub Actions, og den første del bruger `pyyaml`, som ikke
findes i `.venv`. Til task-0011 måtte de klippes ud med et midlertidigt script.
Med én fil, som både workflowet og en lokal kørsel kalder, er der én kilde, og
en ændring kan prøves før en pull request.

## Færdig når
- [ ] `scripts/validate.py` rummer de tre dele: strukturen af de genbrugelige workflows, selvtesten af `update_compose_image.py` og selvtesten af `compose_lint.py`. Uden argument kører den alle tre. Med `workflows`, `update-image` eller `compose-lint` kører den den ene.
- [ ] Kontrollerne er de samme som før, med samme `::error`-linjer og exit 1 ved fejl.
- [ ] Den første del bruger `ruamel.yaml` og ikke `pyyaml`. Der kommer ingen ny afhængighed.
- [ ] `validate.yaml` installerer `requirements.txt` og kalder scriptet, ét trin pr. del. `pyyaml` installeres ikke længere.
- [ ] Lokalt med `.venv` er alle tre dele grønne. En workflow med et fjernet input og et job uden `timeout-minutes` fanges stadig. Det er prøvet på en kopi, ikke committet.
- [ ] Valideringen er grøn i GitHub.
- [ ] README nævner den lokale kommando. `CLAUDE.md` passer: stakken, kommandoen og mappestrukturen.

## Hvad vi ikke rører
- Hvad der valideres. Nye kontroller kommer med task-0012 og task-0014.
- De genbrugelige workflows.

## Afhænger af
intet

## Beslutninger
- BESLUTTET: Valideringen flyttes ud i `scripts/validate.py`, og alle dele bruger `ruamel.yaml`. Svar fra mennesket 2026-12-01. Afvist: et script, der klipper delene ud af `validate.yaml`.

## Åbne punkter
intet

## Indvendinger

## Developers noter
<Alt over denne overskrift ejes af architect. Alt under skrives kun af developer.>

Bygget i architects tråd efter menneskets ja, uden for rollerne, som task-0011.

**Lavet:**
- `scripts/validate.py` med `del_workflows`, `del_update_image` og `del_compose_lint`. Koden er klippet ordret ud af `validate.yaml` med et hjælpescript, ikke skrevet af. Ændret er kun: importerne samlet øverst, `sys.exit(1)` blevet til `return 1`, og `yaml.safe_load` blevet til `YAML(typ='safe').load` fra `ruamel.yaml`. Scriptet skifter selv til repoets rod, så det kan kaldes hvorfra som helst.
- `validate.yaml`: et trin installerer `requirements.txt`, og tre trin kalder hver sin del. `pyyaml` installeres ikke længere.
- README under *Udgivelse af dette repo* og `CLAUDE.md` (stak, kommando, mappestruktur).

**Efterprøvet lokalt** med `.venv` og Docker: alle tre dele er grønne. På en kopi af workflows uden inputtet `compose_path` og uden `timeout-minutes` på deploy-update-jobbet giver delen `workflows` begge fejl og exit 1. En ukendt del giver exit 2. Med `ruamel.yaml` ser delen `workflows` de samme inputs, outputs og secrets som før.

**Ikke efterprøvet:** Kørslen i GitHub. Den kommer med den næste pull request eller det næste push til `main`.
