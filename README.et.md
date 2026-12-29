# Eesti sõnamäng

Eestikeelne sõnamäng, mida mängitakse brauseris: üksi arvuti vastu või kuni neljakesi, igaüks oma seadmes. Mängijad laovad tähtedest lauale sõnu, mis ristuvad nagu ristsõnas. Üks inimene käivitab serveri ja saadab teistele lingi. Teised ei pea midagi paigaldama ega kontot looma.

Mäng tunneb eesti sõnade käände- ja pöördevorme. Tähtede valik ja arv, ka õ, ä, ö, ü, š ja ž puhul, vastab eestikeelse Scrabble'i ametlikule tähejaotusele.

> [README in English](README.md)

![Mäng nelja mängijaga: mängulaud, punktid, käigud ja sõnumid](screenshots/web_game.webp)

| Avaleht | Ootesaal | Telefonis |
|---|---|---|
| ![Avaleht päeval: mängulaud ja riiul sõnaga MÄNGIME](screenshots/web_first_page.webp) | ![Ootesaal õhtul: toa kood ja neli mängijat](screenshots/web_waiting_room.webp) | ![Sama mäng telefonis](screenshots/web_phone.webp) |

## Võimalused

- **Mängijad.** Mängijaid on kaks kuni neli, nende seas võib olla nii inimesi kui ka arvutivastaseid. Arvutivastane on kas lihtne või tugev.
- **Vormimäng.** Tavalise mängu asemel saad avalehel valida vormimängu, kus lisapunkte toovad ka käänded ja pöörded.
- **Doomino.** Mõnel klotsil on kaks tähte: KA + TU + S = KATUS. Kui tähed on kõrvuti, saad selle klotsiga laduda sõna ainult vasakult paremale, kui teineteise all, siis ainult ülalt alla.
- **Kutse.** Mänguga saab liituda lingi või neljatähelise koodiga.
- **Vihje.** Kui sa ise sõna ei leia, küsi vihjet. Teised näevad, et sa seda tegid. Mängu looja saab vihjed välja lülitada.
- **Lubamatu käik.** Kui käik ei sobi, ütleb mäng, miks.
- **Heakskiit.** Sõna, mida sõnastikus ei ole, võib siiski lauale panna, kui teised mängijad selle heaks kiidavad.
- **Vaidlustamine.** Viimase käigu saab vaidlustada. Arvuti käigu saad vaidlustada siis, kui oled mängus ainus inimene.
- **Aeg.** Soovi korral saab mängu luues valida käiguaja või malekella.
- **Parimad tulemused.** Mängu lõpus saad vaadata tavalise mängu, vormimängu ja Doomino viit parimat tulemust, eraldi kahe, kolme ja nelja mängijaga mängude kohta. Kui jõuad nende hulka, saad oma nime ja tulemuse tabelisse lisada. Arvuti tulemusi tabelis ei ole, samuti nende omi, kes mängus vihjet küsisid.
- **Vestlus ja käigud.** Sõnumid ja käigud on ühes loendis ajalises järjekorras.
- **Sõnavormid.** Kui vajutad käikude loendis sõnale, avaneb sedel, kust näed, mis sõna see on ja mis vormis. Näiteks võib VÄIL olla sõna *väil* nimetav või sõna *väi* alalütlev. Sedelil on ka link [Sõnaveebi](https://sonaveeb.ee).
- **Teise mängija käik.** Kui keegi teine käib, kostab kõigepealt koputus ja siis ilmuvad tähed ükshaaval lauale. Helid saab välja lülitada.
- **Sätted.** Valida on kaks mängulauda, kuus tausta ja kaks loendi kujundust. Kui aken on piisavalt suur, saab valida ka 3D-vaate.
- **Tagasi mängu.** Kui laadid lehe uuesti, oled kohe mängus tagasi. Kui tuled hiljem, on avalehel nupp, millega saad pooleli jäänud mängu jätkata. Kui kõik on mängust lahkunud, hoiab server seda alles veel kuus tundi. Serveri uue versiooni käivitamine mänge ei lõpeta: need jätkuvad mõne sekundi pärast ise.

## Käivitamine

Vaja on [uv](https://docs.astral.sh/uv/)-d ja Pythoni versiooni 3.12.

```bash
git clone https://github.com/klauseduard/estonian-scrabble.git
cd estonian-scrabble
uv sync --group server
uv run uvicorn server.app:app
```

Seejärel ava brauseris http://localhost:8000. Esimesel korral võtab käivitamine umbes 40 sekundit, sest server laadib alla Hunspelli sõnastiku ja koostab sõnagraafi, mille järgi arvuti käike otsib. Edaspidi kulub selleks mõni sekund.

Pärast allalaadimist saab esialgu mängida ainult tavalist mängu ja Doominot. Vormimängu jaoks on vaja faili `dict/forms.marshal`, mida siin hoidlas ei ole. Ilma selle failita ei näe sa ka sedelit: kui vajutad käikude loendis sõnale, avaneb kohe Sõnaveeb. Juhised selle koostamiseks leiad failist [docs/lexicon.md](docs/lexicon.md) (inglise keeles).

Kui tahad mängida teistega samas võrgus, lisa viimasele käsule `--host 0.0.0.0`. Ava siis ka ise mäng oma arvuti võrguaadressil (näiteks `http://192.168.1.10:8000`), mitte aadressil localhost, sest kutselink võtab aadressi sinu brauseri aadressiribalt.

Kui mõni mängija ei ole sinuga samas võrgus, peab serveril olema avalik HTTPS-aadress, näiteks pöördproksi (ingl *reverse proxy*) kaudu.

### Docker

Dockeris kasutab mäng sõnastikku `generated`, mida siin hoidlas ei ole. Seepärast katkeb `docker build` värskelt alla laaditud koopias. Koosta kõigepealt failid `generated_forms.txt`, `generated_no_clitic.txt`, `attested_forms.txt` ja `forms.marshal`; need peavad olema kaustas `dict/`. Juhised on failis [docs/lexicon.md](docs/lexicon.md) (inglise keeles). Seejärel käivita:

```bash
docker compose up --build
```

Mäng on aadressil http://localhost:8080 ja avaneb ainult selles arvutis. Kui mängijad on mujal, pane selle ette HTTPS-iga veebiserver.

`docker-compose.yml` piirab seda, mida konteiner teha ja kasutada saab: 1 GB mälu, tavakasutaja õigused ja 100 MB logisid. Kui määrad `SCRABBLE_LOG_DRIVER=journald`, lähevad teated Linuxi süsteemilogisse ja jäävad alles ka siis, kui konteiner uuega asendatakse. Andmed on Dockeri köites (ingl *volume*). Kui määrad muutujaga `SCRABBLE_DATA` andmete jaoks oma kausta, anna see enne konteineri kasutajale: `chown 10001 <kaust>`.

### Serveri seaded

Serverit saab seadistada keskkonnamuutujatega.

| Muutuja | Tähendus |
|---|---|
| `SCRABBLE_LEXICON` | sõnastik: `hunspell` (vaikimisi) või `generated` |
| `SCRABBLE_PUBLIC_URL` | mängu avalik aadress, näiteks `https://example.org/scrabble/`; seda on vaja, et suhtlusvõrgustikud näitaksid jagatud lingi juures pilti (ilma selleta mäng töötab, aga pilt võib eelvaatest puududa) |
| `SCRABBLE_ADMIN_PASSWORD` | lehe `/admin` parool (ilma selleta on leht välja lülitatud); lehel on näha, kes mängib ja mis ajast saadik |
| `SCRABBLE_GAMES` | fail, kuhu server salvestab mängud taaskäivitamise ajaks; failis `docker-compose.yml` on see juba määratud (ilma selleta lähevad mängud taaskäivitamisel kaotsi) |
| `SCRABBLE_RESULTS` | fail, kuhu server salvestab parimad tulemused koos mängijate nimedega; failis `docker-compose.yml` on see juba määratud (ilma selleta tabeleid ei ole) |
| `SCRABBLE_WORD_LOG` | fail, kuhu server kogub sõnad, mida mäng ei tundnud (ilma mängijate nimedeta); Dockeris näiteks `/data/words.tsv` |

## Kuidas mängida

1. Sisesta oma nimi.
2. Vali arvutivastane või loo mäng ja saada teistele link.
3. Vali riiulilt täht ja siis laualt ruut, kuhu selle paned. Arvutis saad tähti ka lohistada.
4. Kuni käik on kinnitamata, saad tähe tagasi võtta: vajuta laual selle peale.
5. Kui sõna on valmis, vajuta **Kinnita käik**.

Tavaline mäng käib Scrabble'i reeglite järgi, tähed on eesti omad. Kui paned ühe käiguga lauale kõik seitse tähte, saad 50 lisapunkti. Reeglid leiad nupu **Abi** alt, kujunduse ja helid nupu **Sätted** alt.

Vormimäng käib samade reeglite järgi, aga lisaks on mängijatel kaks ühist kaarti: ühel on 14 käände, teisel 14 tegusõnavormi lahtrid. Kui paned lauale sõna mõnes neist vormidest, võid selle vormi lahtri märkida ja saad 5, 10 või 15 lisapunkti. Iga lahtrit saab mängu jooksul märkida ainult ühe korra ja punktid lähevad sellele, kes teeb seda esimesena. Tähed F, Š, Z ja Ž ei ole kotis, vaid laua kõrval. Oma käigul võid neist ühe sõnas kasutada.

### Kas tugevat arvutivastast saab võita?

Saab küll: pildil on mäng, mille inimene võitis 385 : 343. Sõna LUGEJAT, millega ta pani korraga lauale kõik seitse tähte, tõi talle 100 punkti. Arvuti kaalub kõiki käike, mida ta oma tähtedega leiab, kuid ei tea teiste tähti ega mõtle nende järgmisele käigule.

![Lõppenud mäng: laual on ka sõna LUGEJAT, inimene on võitnud tugevat arvutivastast 385 : 343](screenshots/web_win.webp)

## Sõnastik

Sõnastikke on kaks ja mõlemad tunnevad sõnade muutevorme.

- **`hunspell`** on LibreOffice'i eesti sõnastik, mida on selle mängu jaoks parandatud. Server laadib selle alla esimesel käivitamisel. See sõnastik moodustab liitsõnu ise, ka selliseid, mida keegi ei kasuta. Inimene võib neid lauale panna, arvuti liitsõnu ei kasuta.
- **`generated`** sisaldab 3,2 miljonit vormi: [Vabamorfi](https://github.com/Filosoft/vabamorf) leksikoni sõnad ja liitsõnad, mida on kasutatud eestikeelses Vikipeedias. See on rangem ja parem, aga tuleb eraldi koostada. Selle sõnastikuga on inimestel ja arvutil lubatud samad sõnad.

[docs/algorithms.md](docs/algorithms.md) (inglise keeles) seletab, kuidas miljonid vormid mahuvad ühte megabaiti ja kuidas arvuti leiab kõik lubatud käigud.

## Töölauaversioon

Projekt algas 2025. aastal Pygame'i programmina, millega saab mängida mitmekesi ühe arvuti taga. Programm töötab endiselt, nii eesti kui ka inglise keeles:

```bash
uv sync
uv run python main.py
```

![Töölauaversioon: laual on sõna HÕLM](screenshots/valid_word.png)

## Kood

| Kaust või fail | Sisu |
|---|---|
| `game/` | reeglid, sõnade kontroll, käikude otsimine |
| `server/` | FastAPI server: mängutoad, WebSocketi sõnumid, admin-leht |
| `web/` | veebileht: tavaline JavaScript ja CSS, kompileerida ei ole vaja midagi |
| `wordlist.py`, `tools/`, `data/` | sõnastikud ja nende koostamine |
| `main.py`, `ui/` | töölauaversioon |
| `tests/` | testid |
| `docs/` | dokumentatsioon |

Testid käivitab käsk:

```bash
uv run python -m unittest discover tests
```

Projekti käsud ja reeglid on failis [CLAUDE.md](CLAUDE.md) (inglise keeles).

Kui leiad vea või tahad midagi ette panna, kirjuta sellest [GitHubis](https://github.com/klauseduard/estonian-scrabble/issues) või aadressil klaus.eduard@gmail.com.

## Päritolu ja litsents

See on hobiprojekt ja ühtlasi katse programmeerida tehisaru abil. Töölauaversioon valmis 2025. aastal Cursoriga, veebiversioon 2026. aastal Claude Code'iga.

Koodi võib kasutada MIT-litsentsi tingimustel. Scrabble on kaubamärk, mille omanikega see mäng ei ole seotud.

Helid kaustas `web/snd/` on vabalt kasutatavad (CC0). Need on pärit Kenney pakkidest [Casino Audio](https://kenney.nl/assets/casino-audio), [Impact Sounds](https://kenney.nl/assets/impact-sounds) ja [RPG Audio](https://kenney.nl/assets/rpg-audio), klahvide helid aga unicaegames'i pakist [Keyboard Soundpack 1](https://opengameart.org/content/keyboard-soundpack-1-typing-and-single-keystrokes).
