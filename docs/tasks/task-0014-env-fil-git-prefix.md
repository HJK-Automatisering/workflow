---
nummer: task-0014
titel: env-fil-reglen: compose-filens mappe fra git, og selvtest af afgrænsningen
status: afsluttet
kilde: interview
oprettet: 2026-12-01
---

# task-0014 — env-fil-reglen: compose-filens mappe fra git, og selvtest af afgrænsningen

## Hvad og hvorfor
Siden task-0007 ser `env-fil` kun efter en committet `.env` eller `stack.env`
i compose-filens egen mappe. Mappen findes i dag ved at sammenligne den
opløste sti med repo-roden. Går stien gennem et symlink eller en junction,
kan den opløste sti ligge uden for roden, og så går scriptet ned i stedet for
at melde noget. Afgrænsningen er heller ikke dækket af selvtesten.

## Færdig når
- [ ] Compose-filens mappe relativt til repo-roden findes af git selv (`git rev-parse --show-prefix` fra compose-filens mappe), ikke ved at sammenligne opløste stier.
- [ ] Kan git ikke give mappen, springes tjekket over med en advarsel, som når git mangler. Scriptet går aldrig ned på det.
- [ ] Selvtesten i `scripts/validate.py` opretter et midlertidigt git-repo og viser, at en committet `.env` i roden ikke giver en fejl, mens en committet `.env` og `stack.env` i compose-filens mappe gør. En compose-fil nået gennem et symlink giver ingen nedbrud.
- [ ] Opførslen er ellers som i `v1.3.0`. README passer stadig.
- [ ] Valideringen er grøn lokalt og i GitHub.

## Hvad vi ikke rører
- `env_file:`-tjekket i compose-filen.
- Hvilke filnavne der tæller.

## Afhænger af
task-0013. Selvtesten skal ligge i `scripts/validate.py`.

## Beslutninger
- BESLUTTET: De to emner på tavlen om env-fil-reglen er én opgave. De handler om samme afgrænsning.

## Åbne punkter
intet

## Indvendinger

## Developers noter
<Alt over denne overskrift ejes af architect. Alt under skrives kun af developer.>

Bygget i architects tråd efter menneskets ja, uden for rollerne.

**Lavet:**
- `lint_env_filer` i `scripts/compose_lint.py`: ét kald `git rev-parse --show-toplevel --show-prefix` fra compose-filens mappe (`path.absolute()`, ikke opløst) giver både repo-roden og mappen relativt til den. Sammenligningen med `resolve().relative_to()` er væk. Giver git ingen rod, springes tjekket over med en advarsel.
- Trin 7 i `del_compose_lint` i `scripts/validate.py`: et midlertidigt git-repo med `deploy/docker-compose.yml` (kopi af `ok/en-service.yml`). En `.env` i roden giver ingen fejl. `deploy/.env` og `deploy/stack.env` giver hver én fejl. Gennem et symlink til `deploy/` giver de samme to fejl og intet nedbrud. Kun `git add`, ingen commit.

**Efterprøvet lokalt** med `.venv` og Docker: selvtesten er grøn. Symlink-delen sprang over, fordi Windows kræver rettigheder til symlinks; den kører i Actions. I hånden gennem en junction uden for repoet: det gamle og det nye script finder begge `deploy/.env` uden nedbrud. Det gamle nedbrud er ikke genskabt lokalt, men koden, der kunne gå ned, findes ikke længere.

README er uændret, fordi reglens opførsel er den samme.
