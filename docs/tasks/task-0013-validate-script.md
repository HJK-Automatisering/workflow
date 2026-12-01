---
nummer: task-0013
titel: Valideringen i scripts/validate.py, så den kan køres lokalt
status: planlagt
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
