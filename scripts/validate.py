r"""Validering af dette repo: de genbrugelige workflows og begge scripts.

Koeres af `.github/workflows/validate.yaml`, ét trin pr. del, og lokalt fra
repoets rod med `.venv`:

    .venv\Scripts\python.exe scripts\validate.py              (alle dele)
    .venv\Scripts\python.exe scripts\validate.py compose-lint (én del)

Delene er `workflows`, `update-image` og `compose-lint`. Fejl skrives som
`::error`-linjer, saa de bliver til annotationer i Actions. Exit 1 ved fejl.
Lokalt uden Docker springer compose-lint over compose-tjekket, og saa fejler
den del, fordi tjekket skal koere paa et godt eksempel - som i Actions.
"""

import argparse
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ruamel.yaml import YAML

ROD = Path(__file__).resolve().parent.parent


def del_workflows() -> int:
    """De genbrugelige workflows: kontrakten udadtil og hvert jobs grundindstillinger.

    De afproeves ellers foerst naar et projekt kalder dem, saa en fejl i main
    rammer alle projekter samtidig.
    """

    # Ét sæt kontroller, flere workflows. Inputs og outputs der staar her,
    # er kontrakten udadtil: forsvinder et af dem, fejler kaldere der
    # bruger det. Nye kan tilfoejes frit; eksisterende fjernes kun med v2.
    WORKFLOWS = {
        '.github/workflows/docker-publish.yaml': dict(
            job='build',
            inputs=('image_name', 'platforms', 'dockerfile', 'sign', 'protect_release_tags',
                    'scan'),
            outputs=('digest', 'version', 'tags', 'image'),
            # Images der koeres med `docker run` i et run-trin, og som
            # Dependabot ikke kan se. Et tag alene kan flyttes til et andet
            # program; digesten kan ikke.
            pinnede_images=('TRIVY_IMAGE',),
        ),
        '.github/workflows/deploy-update.yaml': dict(
            job='deploy-update',
            inputs=('compose_path', 'service', 'image', 'digest', 'version'),
            outputs=(),
            # Valgfrie secrets er ogsaa kontrakt: forsvinder en, fejler
            # kaldere der sender den - bliver en paakraevet, fejler alle
            # dem der ikke goer.
            valgfrie_secrets=('deploy_bot_app_id', 'deploy_bot_private_key'),
        ),
        '.github/workflows/compose-lint.yaml': dict(
            job='compose-lint',
            inputs=('compose_path',),
            outputs=(),
        ),
    }

    alle_fejl = 0
    for path, krav in WORKFLOWS.items():
        with open(path, encoding='utf-8') as fh:
            wf = YAML(typ='safe').load(fh)

        fejl = []

        # YAML 1.1 (pyyaml) laeser den noegne noegle `on:` som boolean True; YAML 1.2
    # (ruamel) laeser den som teksten `on`. Begge godtages.
        triggers = wf.get('on', wf.get(True)) or {}
        if 'workflow_call' not in triggers:
            fejl.append('mangler `on: workflow_call` - er ikke laengere genbrugeligt, '
                        'og alle kaldere vil fejle')

        wc = triggers.get('workflow_call') or {}
        jobs = wf.get('jobs') or {}
        job_navn = krav['job']
        job = jobs.get(job_navn) or {}
        if not job:
            fejl.append(f'jobbet `{job_navn}` findes ikke - outputs og kontroller '
                        f'nedenfor forudsaetter det')
        job_outputs = set(job.get('outputs') or {})

        # Et workflow_call-output der peger paa et job-output der ikke findes,
        # bliver en tom streng hos kalderen i stedet for en fejl.
        marker = f'jobs.{job_navn}.outputs.'
        for navn, spec in (wc.get('outputs') or {}).items():
            vaerdi = str((spec or {}).get('value', ''))
            if marker in vaerdi:
                ref = vaerdi.split(marker)[1].split('}')[0].strip()
                if ref not in job_outputs:
                    fejl.append(f'output `{navn}` peger paa {marker}{ref}, '
                                f'som ikke findes. Kalderen faar en tom streng.')

        # Standarden er 6 timer og read-all; begge skal vaere sat bevidst,
        # i hvert job.
        for navn, spec in jobs.items():
            for noegle in ('permissions', 'timeout-minutes'):
                if noegle not in (spec or {}):
                    fejl.append(f'jobbet `{navn}` mangler `{noegle}`')

        for navn in krav['inputs']:
            if navn not in (wc.get('inputs') or {}):
                fejl.append(f'input `{navn}` er forsvundet - kaldere der saetter '
                            f'det vil fejle')

        for navn in krav['outputs']:
            if navn not in (wc.get('outputs') or {}):
                fejl.append(f'output `{navn}` er forsvundet - kaldere der laeser '
                            f'det faar en tom streng')

        for navn in krav.get('valgfrie_secrets', ()):
            spec = (wc.get('secrets') or {}).get(navn)
            if spec is None:
                fejl.append(f'secret `{navn}` er forsvundet - kaldere der sender '
                            f'den vil fejle')
            elif (spec or {}).get('required'):
                fejl.append(f'secret `{navn}` er blevet paakraevet - kaldere der '
                            f'ikke sender den vil fejle')

        for env_navn in krav.get('pinnede_images', ()):
            ref = str((job.get('env') or {}).get(env_navn, ''))
            if not re.fullmatch(r'[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}', ref):
                fejl.append(f'`jobs.{job_navn}.env.{env_navn}` skal vaere pinnet som '
                            f'<image>:<version>@sha256:<digest>, men er {ref!r}. Et tag '
                            f'alene kan flyttes til et andet program.')

        # Bindestreger i input- og secretnavne laeses som minus i
        # GitHub-udtryk.
        for slags, navne in (('input', wc.get('inputs')), ('secret', wc.get('secrets'))):
            for navn in (navne or {}):
                if '-' in navn:
                    fejl.append(f'{slags} `{navn}` indeholder bindestreg. '
                                f'I udtryk laeses den som minus - brug _ i stedet.')

        if fejl:
            for f in fejl:
                print(f'::error file={path}::{f}')
            alle_fejl += len(fejl)
            continue

        print(f'{path}: ok')
        print('  inputs :', ', '.join(sorted(wc.get('inputs') or {})))
        print('  outputs:', ', '.join(sorted(wc.get('outputs') or {})))
        if wc.get('secrets'):
            print('  secrets:', ', '.join(sorted(wc['secrets'])))

    if alle_fejl:
        return 1
    return 0


def del_update_image() -> int:
    """Selvtest af scripts/update_compose_image.py.

    Scriptet er det deploy-update.yaml skriver i projekternes compose-filer
    med. Rettes det, skal det stadig kun roere image-linjen paa den angivne
    service - ellers faar alle projekter en uventet diff ved naeste release.
    """

    script = 'scripts/update_compose_image.py'
    eksempel = Path('tests/compose/deploy-example.yml')
    nyt_image = 'ghcr.io/hjk-automatisering/example-app:9.9.9'

    arbejdsfil = Path(tempfile.mkdtemp()) / eksempel.name
    shutil.copyfile(eksempel, arbejdsfil)
    foer = eksempel.read_text(encoding='utf-8').splitlines(keepends=True)

    def koer(*args):
        return subprocess.run([sys.executable, script, str(arbejdsfil), *args],
                              capture_output=True, text=True, encoding='utf-8')

    fejl = []

    # 1) Aendring: exit 0, og praecis én linje er anderledes - image-linjen paa web.
    r = koer('web', nyt_image)
    if r.returncode != 0:
        fejl.append(f'forventede exit 0 ved aendring, fik {r.returncode}: {r.stderr.strip()}')
    efter = arbejdsfil.read_text(encoding='utf-8').splitlines(keepends=True)
    aendret = [l for l in difflib.ndiff(foer, efter) if l[:1] in ('-', '+')]
    if len(aendret) != 2:
        fejl.append(f'forventede praecis én aendret linje (2 diff-linjer), fik {len(aendret)}:')
        fejl.extend('  ' + l.rstrip() for l in aendret)
    elif not (aendret[0].startswith('-') and 'image:' in aendret[0]
              and 'example-app:1.4.2' in aendret[0]
              and aendret[1].startswith('+') and nyt_image in aendret[1]
              and '# sidste release' in aendret[1]):
        fejl.append('den aendrede linje er ikke image-linjen paa web, eller kommentaren '
                    'bag den er vaek:')
        fejl.extend('  ' + l.rstrip() for l in aendret)

    # 2) Idempotens: samme kald igen giver exit 3 og roerer ikke filen.
    r = koer('web', nyt_image)
    if r.returncode != 3:
        fejl.append(f'forventede exit 3 naar vaerdien allerede staar der, fik {r.returncode}')
    if arbejdsfil.read_text(encoding='utf-8').splitlines(keepends=True) != efter:
        fejl.append('filen blev aendret ved et kald der ikke skulle aendre noget')

    # 3) Ukendt service: exit 1 og en ::error::-linje, ikke en traceback.
    r = koer('findes-ikke', nyt_image)
    if r.returncode != 1 or '::error' not in r.stderr:
        fejl.append(f'forventede exit 1 og ::error ved ukendt service, fik '
                    f'{r.returncode}: {r.stderr.strip()[:200]}')

    def nulstil():
        shutil.copyfile(eksempel, arbejdsfil)

    def diff_mod(reference):
        nu = arbejdsfil.read_text(encoding='utf-8').splitlines(keepends=True)
        return [l for l in difflib.ndiff(reference, nu) if l[:1] in ('-', '+')]

    # 4) Flere services: web og worker deler image. Exit 0, praecis to
    #    aendrede linjer, begge image-linjer, og kommentaren paa web bevaret.
    nulstil()
    r = koer('web,worker', nyt_image)
    if r.returncode != 0:
        fejl.append(f'forventede exit 0 ved web,worker, fik {r.returncode}: {r.stderr.strip()}')
    aendret = diff_mod(foer)
    minus = [l for l in aendret if l.startswith('-')]
    plus = [l for l in aendret if l.startswith('+')]
    if len(minus) != 2 or len(plus) != 2:
        fejl.append(f'forventede praecis to aendrede linjer ved web,worker (4 diff-linjer), '
                    f'fik {len(aendret)}:')
        fejl.extend('  ' + l.rstrip() for l in aendret)
    elif not (all('image:' in l and 'example-app:1.4.2' in l for l in minus)
              and all(nyt_image in l for l in plus)
              and any('# sidste release' in l for l in plus)):
        fejl.append('de aendrede linjer ved web,worker er ikke de to image-linjer, eller '
                    'kommentaren paa web er vaek:')
        fejl.extend('  ' + l.rstrip() for l in aendret)
    if 'changed=web,worker' not in r.stdout.splitlines():
        fejl.append(f'forventede linjen `changed=web,worker` paa stdout, fik: {r.stdout.strip()!r}')
    efter_begge = arbejdsfil.read_text(encoding='utf-8').splitlines(keepends=True)

    # 5) Idempotens med flere services: begge staar der, exit 3, filen uroert.
    r = koer('web,worker', nyt_image)
    if r.returncode != 3:
        fejl.append(f'forventede exit 3 naar begge services staar paa versionen, fik {r.returncode}')
    if diff_mod(efter_begge):
        fejl.append('filen blev aendret ved et kald med web,worker der ikke skulle aendre noget')

    # 6) Delvis idempotens: kun worker er sat tilbage. Exit 0, praecis én
    #    aendret linje, og kun worker i changed=.
    r = koer('worker', 'ghcr.io/hjk-automatisering/example-app:1.4.2')
    if r.returncode != 0:
        fejl.append(f'kunne ikke saette worker tilbage til 1.4.2: exit {r.returncode}')
    r = koer('web,worker', nyt_image)
    if r.returncode != 0:
        fejl.append(f'forventede exit 0 naar kun worker mangler, fik {r.returncode}: {r.stderr.strip()}')
    if diff_mod(efter_begge):
        fejl.append('efter delvis opdatering er filen ikke identisk med filen efter fuld opdatering:')
        fejl.extend('  ' + l.rstrip() for l in diff_mod(efter_begge))
    if 'changed=worker' not in r.stdout.splitlines():
        fejl.append(f'forventede linjen `changed=worker` ved delvis opdatering, fik: {r.stdout.strip()!r}')

    # 7) Vaernet: db peger paa postgres, ikke app-imaget. Exit 1, fejlen
    #    naevner begge navne, filen uroert. Ogsaa naar db staar i en liste.
    for services in ('db', 'web,db'):
        nulstil()
        r = koer(services, nyt_image)
        if r.returncode != 1 or '::error' not in r.stderr:
            fejl.append(f'forventede exit 1 og ::error ved `{services}` (forkert image-navn), fik '
                        f'{r.returncode}: {r.stderr.strip()[:200]}')
        elif not ('postgres' in r.stderr and 'ghcr.io/hjk-automatisering/example-app' in r.stderr):
            fejl.append(f'fejlen ved `{services}` naevner ikke baade `postgres` og det nye navn: '
                        f'{r.stderr.strip()[:300]}')
        if diff_mod(foer):
            fejl.append(f'filen blev aendret ved `{services}`, selvom vaernet skulle stoppe alt')

    # 8) Ukendt service i en liste: exit 1, og web er heller ikke aendret.
    nulstil()
    r = koer('web,findes-ikke', nyt_image)
    if r.returncode != 1 or '::error' not in r.stderr:
        fejl.append(f'forventede exit 1 og ::error ved web,findes-ikke, fik '
                    f'{r.returncode}: {r.stderr.strip()[:200]}')
    if diff_mod(foer):
        fejl.append('filen blev aendret ved web,findes-ikke, selvom én service fejlede')

    if fejl:
        for f in fejl:
            print(f'::error file={script}::{f}')
        return 1
    print(f'{script}: ok (aendring, idempotens, ukendt service, flere services, '
          f'delvis idempotens, vaern mod forkert image-navn)')
    return 0


def del_compose_lint() -> int:
    """Selvtest af scripts/compose_lint.py mod tests/compose/.

    Lint-scriptet koerer i alle projekters pull requests og foer hver
    deploy-commit. En regel der strammes ved et uheld, goer alle releases
    roede paa én gang - og en regel der loesnes, lukker det igennem den
    skulle stoppe. Derfor: ét godt eksempel skal passere, ét daarligt
    eksempel pr. regel skal fejle paa netop den regel og ingen anden, og
    undtagelserne skal virke begge veje. Regelnavnene staar fast her, fordi
    de deles med README og agenternes deploy-kontrakt.
    """

    script = 'scripts/compose_lint.py'
    REGLER = (
        'build', 'latest', 'privileged', 'docker-sock', 'bind-mount', 'host-adgang',
        'hemmelighed', 'env-vaerdi', 'env-fil', 'restart', 'mem-limit', 'logging',
        'ports', 'container-name', 'eksternt-netvaerk', 'alias', 'unoedigt-netvaerk',
        'implicit-netvaerk', 'kontakt',
    )
    # Fund der ikke er regler. Et eksempel maa ikke snuble over dem - saa
    # viser det ikke det, det skulle.
    ANDRE = ('yaml', 'compose', 'struktur')

    def koer(fil):
        r = subprocess.run([sys.executable, script, str(fil)],
                           capture_output=True, text=True, encoding='utf-8')
        return r.returncode, r.stdout + r.stderr

    def linjer(out, niveau):
        return [l for l in out.splitlines() if l.startswith(f'::{niveau}')]

    fejl = []

    # 1) Gode eksempler, inkl. referencen fra README og eksempelfilen til
    #    update_compose_image.py: exit 0 og ingen fejl. Advarsler er
    #    tilladt - men ikke om at compose-tjekket blev sprunget over;
    #    docker findes paa runneren, og tjekket skal koere.
    gode = sorted(Path('tests/compose/ok').glob('*.yml')) + [Path('tests/compose/deploy-example.yml')]
    if len(gode) < 2:
        fejl.append('forventede mindst ét godt eksempel i tests/compose/ok/')
    for fil in gode:
        rc, out = koer(fil)
        if rc != 0 or linjer(out, 'error'):
            fejl.append(f'{fil}: forventede exit 0 uden fejl, fik exit {rc}:')
            fejl.extend('  ' + l for l in linjer(out, 'error'))
        if '[compose]' in out:
            fejl.append(f'{fil}: compose-tjekket gav et fund paa et godt eksempel: '
                        + '; '.join(l for l in out.splitlines() if '[compose]' in l))

    # 2) Ét daarligt eksempel pr. regel: exit 1, mindst én ::error med netop
    #    den regel, og ingen fejl paa andre regler. Filnavnet er regelnavnet,
    #    saa en regel uden eksempel - eller et eksempel uden regel - opdages.
    eksempler = {p.stem: p for p in Path('tests/compose/fejl').glob('*.yml')}
    for regel in sorted(set(REGLER) - set(eksempler)):
        fejl.append(f'reglen `{regel}` har intet eksempel i tests/compose/fejl/{regel}.yml')
    for navn in sorted(set(eksempler) - set(REGLER)):
        fejl.append(f'tests/compose/fejl/{navn}.yml svarer ikke til en kendt regel')
    for regel in REGLER:
        fil = eksempler.get(regel)
        if fil is None:
            continue
        rc, out = koer(fil)
        errors = linjer(out, 'error')
        if rc != 1:
            fejl.append(f'{fil}: forventede exit 1, fik {rc}')
        if not any(f'[{regel}]' in l for l in errors):
            fejl.append(f'{fil}: ingen ::error med [{regel}]. Output: {out.strip()[:300]!r}')
        andre = sorted({r for r in REGLER + ANDRE if r != regel
                        and any(f'[{r}]' in l for l in errors)})
        if andre:
            fejl.append(f'{fil}: skal kun bryde `{regel}`, men gav ogsaa fejl paa '
                        f'{", ".join(andre)}:')
            fejl.extend('  ' + l for l in errors)

    # 3) Gyldige undtagelser: exit 0, fejlene er blevet advarsler med
    #    regelnavnet og godkenderen, og den gamle undtagelse giver en
    #    advarsel om alderen. `kontakt` er et fund paa stacken uden
    #    service, og undtagelsen naevner en af stackens services.
    fil = Path('tests/compose/undtagelse-gyldig.yml')
    rc, out = koer(fil)
    warnings = linjer(out, 'warning')
    if rc != 0 or linjer(out, 'error'):
        fejl.append(f'{fil}: forventede exit 0 uden fejl, fik exit {rc}:')
        fejl.extend('  ' + l for l in linjer(out, 'error'))
    for regel in ('bind-mount', 'host-adgang', 'kontakt'):
        if not any(f'[{regel}]' in l and 'Undtaget' in l for l in warnings):
            fejl.append(f'{fil}: ingen ::warning med [{regel}] og "Undtaget". '
                        f'Advarsler: {warnings!r}')
    if not any('[undtagelse]' in l and 'aeldre end et aar' in l for l in warnings):
        fejl.append(f'{fil}: ingen ::warning om at undtagelsen er aeldre end et aar')

    # 4) Ugyldige undtagelser: exit 1, hver mangel er sin egen ::error med
    #    [undtagelse], de fejl de skulle daekke staar stadig som ::error,
    #    og den doede undtagelse er en ::warning.
    fil = Path('tests/compose/undtagelse-ugyldig.yml')
    rc, out = koer(fil)
    errors = linjer(out, 'error')
    if rc != 1:
        fejl.append(f'{fil}: forventede exit 1, fik {rc}')
    for mangel in ('godkendt-af', 'dato', 'ukendt regelnavn'):
        if not any('[undtagelse]' in l and mangel in l for l in errors):
            fejl.append(f'{fil}: ingen ::error med [undtagelse] om `{mangel}`')
    for regel in ('bind-mount', 'ports'):
        if not any(f'[{regel}]' in l for l in errors):
            fejl.append(f'{fil}: fejlen paa `{regel}` skulle staa som ::error, fordi '
                        f'undtagelsen er ugyldig')
    if not any('[undtagelse]' in l and 'daekker ingen fejl' in l for l in linjer(out, 'warning')):
        fejl.append(f'{fil}: ingen ::warning om den doede undtagelse')

    # 5) Kontaktpersonen med forkert vaerdi: en fast adresse, en anden
    #    variabel og en standardvaerdi giver hver én fejl paa `kontakt`
    #    paa sin egen service, og stacken faar ikke ogsaa fejlen for at
    #    mangle labelen. Ingen fejl paa andre regler.
    fil = Path('tests/compose/kontakt-forkert-vaerdi.yml')
    rc, out = koer(fil)
    errors = linjer(out, 'error')
    if rc != 1:
        fejl.append(f'{fil}: forventede exit 1, fik {rc}')
    for service in ('web', 'worker', 'cron'):
        if sum(1 for l in errors if f'[kontakt] {service}:' in l) != 1:
            fejl.append(f'{fil}: forventede praecis én ::error med [kontakt] paa `{service}`. '
                        f'Fejl: {errors!r}')
    if any('[kontakt]' in l and 'ingen service har labelen' in l for l in errors):
        fejl.append(f'{fil}: stacken fik ogsaa fejlen for manglende label, selvom labelen findes')
    andre = sorted({r for r in REGLER + ANDRE if r != 'kontakt'
                    and any(f'[{r}]' in l for l in errors)})
    if andre:
        fejl.append(f'{fil}: skal kun bryde `kontakt`, men gav ogsaa fejl paa {", ".join(andre)}')

    # 6) De gamle netvaerk, proxyens og mail-clients: hver linje markeret
    #    `# fejl` i eksemplet giver praecis én fejl paa `eksternt-netvaerk` med
    #    netop den linje, beskeden siger hvad den skal rettes til, og at navnet
    #    ikke kan undtages. Undtagelserne daekker intet. Ingen andre regler.
    for fil, ny in ((Path('tests/compose/proxy-gammelt-navn.yml'), 'proxy'),
                    (Path('tests/compose/mail-gammelt-navn.yml'), 'mail')):
        forventet = sorted(n for n, l in enumerate(fil.read_text(encoding='utf-8').splitlines(), 1)
                           if l.rstrip().endswith('# fejl'))
        rc, out = koer(fil)
        errors = linjer(out, 'error')
        if rc != 1:
            fejl.append(f'{fil}: forventede exit 1, fik {rc}')
        gamle = [l for l in errors if '[eksternt-netvaerk]' in l]
        fundne = sorted(int(l.split(',line=', 1)[1].split('::', 1)[0])
                        for l in gamle if ',line=' in l)
        if fundne != forventet:
            fejl.append(f'{fil}: forventede fejl paa `eksternt-netvaerk` paa linje {forventet}, '
                        f'fik {fundne}: {gamle!r}')
        for l in gamle:
            if f'`{ny}`' not in l or 'kan ikke undtages' not in l:
                fejl.append(f'{fil}: beskeden siger ikke at navnet rettes til `{ny}` og ikke kan '
                            f'undtages: {l}')
        if any('Undtaget' in l for l in linjer(out, 'warning')):
            fejl.append(f'{fil}: en undtagelse daekkede det gamle navn')
        if sum(1 for l in linjer(out, 'warning')
               if '[undtagelse]' in l and 'ikke kan undtages' in l) != 2:
            fejl.append(f'{fil}: forventede to ::warning om undtagelser, der ikke kan daekke det '
                        f'gamle navn')
        andre = sorted({r for r in REGLER + ANDRE if r != 'eksternt-netvaerk'
                        and any(f'[{r}]' in l for l in errors)})
        if andre:
            fejl.append(f'{fil}: skal kun bryde `eksternt-netvaerk`, men gav ogsaa fejl paa '
                        f'{", ".join(andre)}')

    # 7) env-fil-reglens afgraensning: kun en committet .env eller stack.env i
    #    compose-filens egen mappe taeller - den eneste mappe, hvis .env
    #    stacken laeser. Et midlertidigt git-repo; `git add` er nok, fordi
    #    reglen laeser indekset med `git ls-files`. Nås compose-filen gennem et
    #    symlink, maa scriptet ikke gaa ned.
    env_note = 'env-fil-afgraensning'
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / 'repo'
        deploy = repo / 'deploy'
        deploy.mkdir(parents=True)
        compose = deploy / 'docker-compose.yml'
        shutil.copyfile('tests/compose/ok/en-service.yml', compose)
        (repo / '.env').write_text('ROD_VARIABEL=findes-for-upstream\n', encoding='utf-8')

        def git(*args):
            return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                                  encoding='utf-8')

        if git('init', '-q').returncode != 0:
            fejl.append(f'{env_note}: kunne ikke oprette et git-repo i {repo}')
        git('add', '-A')

        def env_fejl(fil):
            rc, out = koer(fil)
            if 'Traceback' in out:
                fejl.append(f'{env_note}: scriptet gik ned paa {fil}: {out.strip()[-300:]!r}')
            return [l for l in linjer(out, 'error') if '[env-fil]' in l]

        # En committet .env i roden er usynlig for stacken og giver ingen fejl.
        fundne = env_fejl(compose)
        if fundne:
            fejl.append(f'{env_note}: en committet .env i roden gav fejl, selvom compose-filen '
                        f'ligger i deploy/: {fundne!r}')

        # En committet .env og stack.env i compose-filens mappe giver hver én fejl.
        (deploy / '.env').write_text('X=1\n', encoding='utf-8')
        (deploy / 'stack.env').write_text('X=1\n', encoding='utf-8')
        git('add', '-A')
        fundne = env_fejl(compose)
        for navn in ('deploy/.env', 'deploy/stack.env'):
            if sum(1 for l in fundne if f'`{navn}`' in l) != 1:
                fejl.append(f'{env_note}: forventede én fejl paa `{navn}`, fik {fundne!r}')
        if any('`.env`' in l for l in fundne):
            fejl.append(f'{env_note}: .env i roden gav en fejl: {fundne!r}')

        # Compose-filen naaet gennem et symlink til deploy/: samme to fejl,
        # intet nedbrud. Paa Windows kraever et symlink ofte rettigheder; saa
        # springes delen over lokalt. I Actions koerer den altid.
        link = repo / 'link'
        try:
            os.symlink(deploy, link, target_is_directory=True)
        except OSError:
            print(f'{env_note}: symlink kunne ikke oprettes her; delen springes over', file=sys.stderr)
        else:
            fundne = env_fejl(link / 'docker-compose.yml')
            if len(fundne) != 2:
                fejl.append(f'{env_note}: gennem et symlink forventede to fejl paa env-fil, '
                            f'fik {fundne!r}')

    if fejl:
        for f in fejl:
            print(f'::error file={script}::{f}')
        return 1
    print(f'{script}: ok ({len(gode)} gode eksempler, {len(REGLER)} regler, gyldig og '
          f'ugyldig undtagelse, kontaktperson med forkert vaerdi, proxyens og mail-clients gamle navne, '
          f'env-fil-reglens afgraensning)')
    return 0


DELE = {
    'workflows': del_workflows,
    'update-image': del_update_image,
    'compose-lint': del_compose_lint,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Valider de genbrugelige workflows og afproev scripts/.')
    parser.add_argument('dele', nargs='*', metavar='del',
                        help=f'en eller flere af {", ".join(DELE)}. Uden argument koeres alle.')
    args = parser.parse_args(argv)
    ukendte = [d for d in args.dele if d not in DELE]
    if ukendte:
        parser.error(f'ukendt del: {", ".join(ukendte)}. Kendte: {", ".join(DELE)}')
    # Stierne i delene er relative til repoets rod, som i Actions.
    os.chdir(ROD)
    rc = 0
    for navn in args.dele or DELE:
        rc |= DELE[navn]()
    return rc


if __name__ == '__main__':
    sys.exit(main())
