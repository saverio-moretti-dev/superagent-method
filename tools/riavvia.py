#!/usr/bin/env python3
"""Riavvio sicuro di una sessione Claude in una scheda di Terminal (dopo /passaggio).

Sostituisce $TMPDIR/riavvia.sh e /tmp/t.scpt, che scrivevano «/exit», «2» o «/clear» nella scheda anche mentre la
sessione lavorava: il testo entrava in coda e un /clear cancellava il contesto senza nota (utente 11/11 15:31:
«stavo per mandare un clear durante i lavori in corso, ti avrebbe riavviato? se sì devi impedirlo»).

Uso:
  riavvia.py NOME TTY CARTELLA                 agente: /exit, poi  cd CARTELLA && claude -n NOME … "/riparti NOME"
  riavvia.py SUPERAGENTE TTY --sup             SUP: /clear, poi "/riparti superagente" (stessa sessione)
                                               (anche SUPERAGENTE-2: «/riparti superagente-2»)
  opzioni:  --attendi MIN   aspetta fino a MIN minuti che le guardie siano verdi (al posto dei vecchi «until … sleep»)
            --prova         controlla e dice cosa farebbe, senza scrivere niente nella scheda
            --senza-ferma   niente passo h (TaskStop/CronDelete prima del riavvio)
            --prima JSON    lista di argomenti di un comando da lanciare a guardie verdi, subito prima del passo h
                            (es. mettere in pausa una coda); poi le guardie si ricontrollano
            --sid SID       sessione attesa: se su TTY ora gira un'altra sessione NOME, uscita 3 e niente riavvio
            --model M       (solo agente) rilancia con questo modello (es. sonnet, claude-sonnet-5-5) e lo FISSA:
                            scrive ~/.claude/passaggi/NOME.modello, che vale per ogni riavvio dopo (anche della guardia)
            --model auto    toglie NOME.modello: si torna al modello letto dalla trascrizione
  ~/.claude/passaggi/NOME.senza-artifact (file vuoto): rilancio senza gli strumenti artifact; tolto il file, tornano
  Modello al rilancio: --model > NOME.modello (letto al momento dell'invio) > trascrizione > predefinito.

Guardie (tutte, ricontrollate subito prima di ogni invio):
  a. la nota ~/.claude/passaggi/NOME.md esiste ed è stata scritta al più 10 minuti prima del LANCIO dello script
     (con --attendi l'età si misura sulla partenza, non su adesso: 11/11 17:43 la nota «scadeva» durante l'attesa);
  b. la sessione NOME è ferma e il suo processo sta proprio su TTY. Ferma = status idle in claude agents --json,
     OPPURE status busy ma la trascrizione dice turno finito (ultima voce = fine turno, file fermo da 20 s):
     claude agents dà «busy» per tutto il tempo in cui un comando in sottofondo è vivo (misurato 11/11 17:46-17:50:
     SUP fermo, http.server 4322 lanciato prima di un /clear → busy per 4 min; ogni riavvio del SUP rifiutato);
  c. al massimo un riavvio per scheda ogni 5 minuti (file di blocco ~/.claude/consumo/riavvii/<tty>.json); il blocco
     di un riavvio finito senza riuscire (processo morto, nessun RIAVVIATO) non vale (23/11);
  d. nessun altro riavvio in attesa per la stessa scheda (ps: altri riavvia.py o il vecchio riavvia.sh); con --attendi,
     se l'altro è partito prima, si esce subito con 3 (GIÀ IN CORSO: se ne occupa lui) invece di aspettare (23/11);
  g. (12/11) nessun sotto-agente vivo o dubbio (<sid>/subagents/*: non «finished» e scritto da < 30 min) e, prima di
     /exit, nessun comando in sottofondo (figli del processo claude, esclusi caffeinate/MCP/LSP): con uno vivo /exit
     apre «Background work is running», e un tasto scritto dopo può chiudere la sessione. Se la finestra compare
     comunque: uscita 6, niente scritto.
Dopo /clear (--sup) basta una quiete di QUIETE_CLEAR_S se la trascrizione nuova ha solo /clear + hook (era ~21 s).
Una guardia rossa = niente invio, motivo stampato e scritto in ~/.claude/consumo/riavvii.log (uscita 2).
Con --attendi ogni CAMBIO di guardia rossa si scrive nel log con l'ora (ATTESA …), così si vede perché non è partito.

Casella d'ingresso e verifica (fallimento dell'11/11 19:40, causa dimostrata su sessione di prova):
  `do script` scrive testo + invio IN CODA a quello che c'è già nella casella: con «rit» già scritto, «/clear»
  è diventato il messaggio normale «rit/clear», il contesto è rimasto, e «/riparti» è partito sul contesto vecchio.
  Quindi, prima di ogni comando:
  e. la casella si svuota con Ctrl-K + Ctrl-U ripetuti (misurato: svuotano anche più righe col cursore in mezzo
     ed escono dal modo shell «!») e si scrive un segno; si legge lo schermo della scheda e il segno deve essere
     da solo nella casella. Blocchi corti: oltre ~60 caratteri in un solo `do script` Claude Code lo prende come
     incolla (i tasti di controllo diventano testo e l'invio non manda);
  f. ogni comando si VERIFICA: /clear = sessionId nuovo sul processo di quel tty (claude agents) + nuova
     trascrizione con la voce <command-name>/clear</command-name>; /riparti = voce <command-name>/riparti</command-name>
     nella trascrizione nuova. Un /clear scritto mentre la sessione lavora (cron, messaggi) resta in coda e parte
     a fine turno: si aspetta finché è occupata. /clear non riuscito: un solo nuovo tentativo, poi uscita 4 e
     niente /riparti (MAI /riparti sul contesto vecchio). /riparti non arrivato: un nuovo tentativo, poi uscita 5.
  Il log scrive l'esito misurato (CLEAR OK sid vecchio → nuovo, RIPARTI OK, oppure FALLITO e perché).

Terminal che non risponde (blocco del 13/11 20:07: osascript appeso 15 s, eccezione non gestita, script morto e blocco
del tty rimasto → chi rilanciava aspettava 300 s): ogni osascript ha 15 s; se scade si scrive «Terminal non risponde da
15 s» nel log e si esce con 7. Il blocco del tty si toglie SEMPRE (anche su eccezione o uscita) se nessun `do script`
è arrivato alla scheda: niente è stato scritto, quindi un nuovo riavvio non fa danni.

Riavvio pulito (G1 B4, 13/11; R40, R78, 12/11 01:06: Monitor doppio e doppioni dopo il riavvio):
  h. prima di /exit o /clear la sessione riceve «Riavvio: esegui ~/.claude/passaggi/FERMA.md NOME» (file scritto qui):
     TaskStop di ogni Monitor/comando in sottofondo, CronDelete di ogni cron (non con --sup), poi l'elenco in
     ~/.claude/passaggi/NOME.pronto (cancellato prima dell'invio: un .pronto vecchio uguale non si riscrive). Si aspetta quel file (FERMA_S) e la sessione ferma. Agente: se dopo restano figli
     in sottofondo, niente /exit (uscita 8). SUP (/clear): si va avanti e il log lo dice; i rimasti li segnala
     l'hook vivi.py --hook (SessionStart clear) e avvio-sup li riconosce. --senza-ferma salta questo passo;
  i. dopo /riparti di un agente: altre sessioni con lo stesso nome (o «NOME (2)») su un altro tty = doppioni. Ferma
     (idle) e sola nella finestra → doppia.chiudi; altrimenti uscita 9 con il motivo (il riavvio è comunque fatto).

Freno (G27, 21/11): se NOME ha già FRENO_N riavvii verificati (righe RIAVVIATO NOME …: verificato, qualunque tty)
negli ultimi FRENO_S secondi, il riavvio è rifiutato: riga FRENO nel log, uscita 10. Un agente che si riavvia di
continuo ha un guasto (nota che non regge, guardia che scatta in giro): lo guarda il coordinatore, non un altro
riavvio. Misura sul log 11-21/11: 317 riavvii veri, mai 3 dello stesso nome in 20 min → soglia 2 in 20 min.
Controllato al lancio e di nuovo subito prima dell'invio (con --attendi un altro riavvio può arrivare nel frattempo).
Eccezione (sì utente 22/12 01:29): il freno NON scatta se NOME ha appena scritto la nota di passaggio (NOME.md, non
ancora letta, scritta da al massimo NOTA_MAX_S): agenti sani che chiudono passi brevi non perdono 15-20 min. Riga
«FRENO SALTATO NOME: nota fresca» nel log. Tetto: con FRENO_TETTO riavvii verificati nella finestra il freno scatta
anche con la nota fresca (un giro senza fine resta fermato). Nota: ogni riavvio che riesce ha già la nota fresca
(guardia della nota), quindi in pratica i riavvii riusciti diventano FRENO_TETTO in FRENO_S, non più FRENO_N.
Con --attendi al lancio vale solo il tetto (la nota può arrivare durante l'attesa); il controllo intero è prima dell'invio.

Variabili d'ambiente (solo per le prove; senza, valori normali):
  RIAVVIA_BLOCCO_S=N      blocco per scheda in secondi (normale 300) — 10 riavvii di fila nelle prove
  RIAVVIA_NOTA_MAX_S=N    età massima della nota in secondi (normale 600)
  RIAVVIA_FERMA_S=N       attesa massima di NOME.pronto in secondi (normale 180)
  RIAVVIA_EXTRA="…"       argomenti in più per claude al rilancio, solo per sessioni PROVA-… (es. --settings);
                          senza --model qui, il modello è quello della sessione vecchia (trascrizione), se no il predefinito
  RIAVVIA_FRENO_N=N       riavvii verificati già fatti che fanno scattare il freno (normale 2; 0 = freno spento)
  RIAVVIA_FRENO_S=N       finestra del freno in secondi (normale 1200)
  RIAVVIA_FRENO_TETTO=N   riavvii verificati oltre i quali il freno scatta anche con la nota fresca (normale 4;
                          <= FRENO_N = eccezione spenta)
  RIAVVIA_PROVA=1         consente --sup su una sessione di prova il cui nome comincia per PROVA-
                          (manda «/riparti <nome in minuscolo>», come «/riparti superagente» per il SUP)
"""
import datetime, glob, json, os, re, subprocess, sys, time

CASA = os.path.expanduser("~")
SCRITTO = False   # True appena un `do script` è arrivato alla scheda: da lì il blocco del tty resta


class TerminalMuto(Exception):
    """osascript non ha risposto entro il timeout (Terminal appeso o lentissimo)."""

PASSAGGI = os.path.join(CASA, ".claude", "passaggi")
BLOCCHI = os.path.join(CASA, ".claude", "consumo", "riavvii")
LOG = os.path.join(CASA, ".claude", "consumo", "riavvii.log")
FERMA_S = int(os.environ.get("RIAVVIA_FERMA_S") or 180)
FERMA_MD = os.path.join(PASSAGGI, "FERMA.md")
TESTO_FERMA = "Riavvio: esegui ~/.claude/passaggi/FERMA.md"   # corto: oltre ~60 caratteri diventa un incolla
TESTO_FERMA_MAX = 60
ISTRUZIONI_FERMA = """# Riavvio in arrivo (riavvia.py, passo h)

Tra poco questa sessione viene riavviata. Prima, senza domande e senza messaggi a nessuno:

1. CronList, poi CronDelete di ogni cron.
2. TaskStop di ogni Monitor e di ogni comando in sottofondo che hai lanciato (gli id sono nei risultati di Monitor e
   di Bash in sottofondo, e nelle loro notifiche). Solo i tuoi.
3. Scrivi ~/.claude/passaggi/NOME.pronto, dove NOME è la parola dopo FERMA.md nel messaggio che hai ricevuto (se non
   c'è: la riga `nome:` della tua nota di passaggio): una riga per cosa fermata (`cron <id> <descrizione>` / `task <id> <descrizione>`), poi `fine`.
   Se non c'era niente: solo `fine`. Scrivilo SEMPRE, anche se esiste già con lo stesso testo: conta l'ora del file.
4. Fine del turno: non fare altro (il riavvio lo fa lo script).
"""
NOTA_MAX_S = int(os.environ.get("RIAVVIA_NOTA_MAX_S") or 10 * 60)
BLOCCO_S = int(os.environ.get("RIAVVIA_BLOCCO_S") or 5 * 60)
_n = os.environ.get("RIAVVIA_FRENO_N")
FRENO_N = int(_n) if _n not in (None, "") else 2
FRENO_S = int(os.environ.get("RIAVVIA_FRENO_S") or 20 * 60)
_t = os.environ.get("RIAVVIA_FRENO_TETTO")
FRENO_TETTO = int(_t) if _t not in (None, "") else 4
SVUOTA = "\x0b\x15"          # Ctrl-K + Ctrl-U: cancella a destra e a sinistra del cursore (a inizio/fine riga unisce)
SEGNO = "QZXRIAVVIO"         # segno scritto dopo lo svuotamento: deve restare da solo nella casella
ATTESA_OCCUPATA_S = 600      # quanto aspettare che un comando in coda parta, se la sessione lavora
QUIETE_S = 20          # trascrizione ferma da almeno tanto per credere al «turno finito»
QUIETE_CLEAR_S = 2     # dopo /clear, se la trascrizione nuova ha solo /clear + hook + metadati (nessun turno): basta
                       # questo. Misura 12/11 20:20: QUIETE_S pieno faceva perdere ~21 s fra «CLEAR OK» e «/riparti»
                       # (il SUP risulta busy per il riavvia.py stesso in sottofondo; trascrizione ferma da 20:20:47)
SOTTOAGENTE_VIVO_S = 120    # trascrizione di un sotto-agente scritta da meno di tanto e non conclusa = vivo
SOTTOAGENTE_DUBBIO_S = 1800 # non conclusa e scritta da meno di 30 min = dubbio → niente riavvio (D4 del 12/11)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vivi import e_normale, e_git_interno, e_mcp  # figli fissi (caffeinate, MCP, LSP): una lista sola, in vivi.py
FINE_TURNO = ("turn_duration", "stop_hook_summary")
SOLO_DATI = {"last-prompt", "tools-used", "bridge-session", "file-history-snapshot", "summary", "custom-title",
             "ai-title", "agent-name", "mode", "session-owner", "cost-state", "atis-latch", "permission-mode"}  # voci che non sono lavoro; ogni altro tipo (anche sconosciuto) conta come lavoro

APPLESCRIPT = [  # testo e tty passati come argomenti: niente testo dentro il codice AppleScript
    "on run argv",
    'tell application "Terminal"',
    "repeat with w in windows",
    "repeat with t in tabs of w",
    "if tty of t is (item 1 of argv) and (count of processes of t) > 0 then",  # 22/12: schede morte «[Processo completato]» con tty riusato
    "do script (item 2 of argv) in t",
    'return "ok"',
    "end if",
    "end repeat",
    "end repeat",
    "end tell",
    'return "scheda non trovata"',
    "end run",
]


def ora():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def registra(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{ora()} {msg}\n")


def tty_corto(t):
    return t.replace("/dev/", "").strip()


def g_nota(nome, t0=None):
    p = os.path.join(PASSAGGI, f"{nome}.md")
    if not os.path.exists(p):
        return f"nota {p} assente (prima /passaggio)"
    eta = (time.time() if t0 is None else t0) - os.path.getmtime(p)
    return None if eta <= NOTA_MAX_S else f"nota {nome}.md scritta {int(eta // 60)} min prima del lancio (serve < {NOTA_MAX_S // 60})"


def sessione(nome):
    try:
        out = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=30).stdout
        return [x for x in json.loads(out or "[]") if stesso_nome(x.get("name"), nome) and x.get("pid")]
    except Exception as e:  # noqa: BLE001
        return e


def stesso_nome(n, nome):
    """NOME o «NOME (2)» (il nome che Claude Code dà a una seconda sessione con lo stesso -n)."""
    n = (n or "").upper().strip()
    return n == nome.upper() or (n.startswith(nome.upper() + " (") and n.endswith(")") and n[len(nome) + 2:-1].isdigit())


def tty_di(pid):
    try:
        return subprocess.run(["ps", "-o", "tty=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _locale(d):
    """Voce «utente» che è solo il segno di un comando locale (/clear, /model…): non apre un turno."""
    c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return isinstance(c, str) and any(k in c for k in ("<local-command-caveat>", "<command-name>", "<local-command-stdout>"))


def stato_voci(voci, dopo_clear=False):
    """UNICA regola (11/11): (True, perché) se dalle voci della trascrizione nessun turno è in corso.
    Dal fondo, saltando i soli metadati: fine turno (turn_duration/stop_hook_summary) o comando locale finito
    (system local_command, con le sue voci «utente» di comando) = ferma; qualunque altra voce, anche sconosciuta
    (user, assistant, queue-operation, attachment, api-request…, scheduled_task_fire del cron) = al lavoro.
    Nessuna voce: ferma solo subito dopo un /clear (sessione nuova vuota), altrimenti non dimostrabile."""
    for d in reversed(voci):
        t = d.get("type")
        if t in SOLO_DATI:
            continue
        if t == "system" and d.get("subtype") == "away_summary":  # riassunto «mentre eri via»: scritto a sessione ferma
            continue
        if t == "system" and d.get("subtype") in FINE_TURNO:
            return True, "turno finito"
        if t == "system" and d.get("subtype") == "local_command":
            return True, "comando locale finito (es. /clear), nessun turno aperto"
        if t == "user" and _locale(d):
            continue
        return False, f"ultima voce della trascrizione: {t} {d.get('subtype') or ''}".strip()
    return (True, "trascrizione vuota dopo /clear") if dopo_clear else (False, "nessuna voce leggibile")


def trascrizione(sid):
    f = glob.glob(os.path.join(CASA, ".claude", "projects", "*", f"{sid}.jsonl")) if sid else []
    return f[0] if f else None


def _senza_model(extra):
    """extra senza la coppia «--model X» (la riga di comando vince su RIAVVIA_EXTRA)."""
    p, out = extra.split(), []
    i = 0
    while i < len(p):
        if p[i] == "--model":
            i += 2
            continue
        if p[i].startswith("--model="):
            i += 1
            continue
        out.append(p[i])
        i += 1
    return " ".join(out)


def valido_modello(m):
    return bool(m) and not m.startswith("-") and all(c.isalnum() or c in "-._" for c in m)


def file_modello(nome):
    return os.path.join(PASSAGGI, f"{nome}.modello")


ARTIFACT = ",mcp__claude-artifacts,Artifact,ArtifactComments,ArtifactData,ArtifactCheck"


def senza_artifact(nome):
    """Strumenti artifact da togliere se esiste NOME.senza-artifact (-7.600 token a ogni avvio, misura 19/12), altrimenti "".
    Sempre tutti insieme: tolto il solo server, Claude Code carica al suo posto Artifact, più grosso (+3.000)."""
    return ARTIFACT if os.path.exists(os.path.join(PASSAGGI, f"{nome}.senza-artifact")) else ""


def preferenza(nome):
    """Modello fissato per l'agente (NOME.modello, prima riga); None se assente o non valido (SUP 15/11: la guardia
    rilanciava SPLICE/VINTED su opus dalla trascrizione subito dopo la scelta di sonnet)."""
    try:
        with open(file_modello(nome)) as h:
            m = (h.readline() or "").strip()
    except OSError:
        return None
    if valido_modello(m):
        return m
    registra(f"MODELLO {nome}: {file_modello(nome)} non valido ({m!r}): ignorato")
    return None


def fissa_preferenza(nome, m):
    """m = nome del modello → scritto in NOME.modello; m = None → file tolto."""
    f = file_modello(nome)
    if m is None:
        if os.path.exists(f):
            os.remove(f)
            registra(f"MODELLO {nome}: preferenza tolta (--model auto)")
        return
    os.makedirs(PASSAGGI, exist_ok=True)
    tmp = f + ".tmp"
    with open(tmp, "w") as h:
        h.write(m + "\n")
    os.replace(tmp, f)
    registra(f"MODELLO {nome}: preferenza fissata {m} ({f})")


def modello_di(sid):
    """Ultimo modello vero (message.model) nella trascrizione della sessione; None se non si legge (SUP 14/11:
    il riavvio deve rilanciare col modello della sessione, non col predefinito: PROVA-B5 haiku → opus)."""
    f = trascrizione(sid)
    if not f:
        return None
    try:
        with open(f, "rb") as h:
            h.seek(max(0, os.path.getsize(f) - 1048576))
            righe = h.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for r in reversed(righe):
        if '"model"' not in r:
            continue
        try:
            m = (json.loads(r).get("message") or {}).get("model")
        except (ValueError, AttributeError):
            continue
        if isinstance(m, str) and m.startswith("claude-") and all(c.isalnum() or c in "-._" for c in m):
            return m
    return None


def turno_finito(sid, dopo_clear=False):
    """stato_voci sulla coda della trascrizione, solo se il file è fermo da QUIETE_S."""
    f = trascrizione(sid)
    if not f:
        return (True, "trascrizione non ancora creata dopo /clear") if dopo_clear else (False, "trascrizione non trovata")
    ferma = time.time() - os.path.getmtime(f)
    with open(f, "rb") as h:
        h.seek(max(0, os.path.getsize(f) - 262144))
        righe = h.read().decode("utf-8", "replace").splitlines()
    voci = []
    for r in righe:
        try:
            voci.append(json.loads(r))
        except ValueError:
            continue
    quiete = QUIETE_CLEAR_S if dopo_clear and solo_clear(voci) else QUIETE_S
    if ferma < quiete:
        return False, f"trascrizione scritta {int(ferma)} s fa (serve {quiete} s)"
    ok, perche = stato_voci(voci, dopo_clear)
    return ok, f"{perche}, ferma da {int(ferma)} s" if ok else perche


def solo_clear(voci):
    """True se la trascrizione (nuova, dopo /clear) non ha nessun turno: solo metadati, allegati degli hook
    (SessionStart:clear), voci «utente» di comando locale e la voce system local_command. Basta una voce assistant,
    un messaggio vero o un tipo sconosciuto e torna False (si aspetta la quiete piena)."""
    visto_clear = False
    for d in voci:
        t = d.get("type")
        if t in SOLO_DATI or t == "attachment" or t == "artifact-comment-monitor":
            continue
        if t == "system" and d.get("subtype") == "local_command":
            visto_clear = True
            continue
        if t == "user" and _locale(d):
            continue
        return False
    return visto_clear


NOTIFICA = re.compile(r"<task-id>([^<]+)</task-id>.*?<status>(completed|failed|killed)</status>", re.S)


def notifiche_fine(f):
    """{id sotto-agente: ora dell'ultima task-notification di fine} dalla trascrizione del padre. Valgono solo le voci
    queue-operation «enqueue» che COMINCIANO con la notifica: lo stesso testo stampato da un comando non conta."""
    out = {}
    try:
        with open(f, encoding="utf-8", errors="replace") as h:
            for r in h:
                if "<task-notification>" not in r or '"enqueue"' not in r:
                    continue
                try:
                    d = json.loads(r)
                except ValueError:
                    continue
                c, q = d.get("content"), _quando(d)
                if d.get("type") != "queue-operation" or d.get("operation") != "enqueue" or q is None \
                        or not isinstance(c, str) or not c.startswith("<task-notification>"):
                    continue
                for blocco in c.split("</task-notification>"):
                    m = NOTIFICA.search(blocco)
                    if m:
                        out[m.group(1)] = max(q, out.get(m.group(1), 0))
    except OSError:
        pass
    return out


def sottoagenti(sid):
    """(vivi, dubbi): sotto-agenti della sessione sid dalle loro trascrizioni <sid>/subagents/*.jsonl.
    Concluso = .meta.json con finished true, oppure ultima voce assistant con stop_reason end_turn, oppure nel padre c'è
    una task-notification completed/failed/killed per quell'id non più vecchia dell'ultima voce (24/11: un agente fermato
    con TaskStop non ha finished né end_turn; se viene ripreso, la voce nuova è dopo la notifica e torna vivo). Non concluso e scritto da < SOTTOAGENTE_VIVO_S = vivo;
    non concluso e scritto da < SOTTOAGENTE_DUBBIO_S = dubbio. claude agents non li lega al padre (D4, 12/11)."""
    f = trascrizione(sid)
    if not f:
        return [], []
    vivi, dubbi, fine = [], [], None
    for s in glob.glob(os.path.join(f[:-len(".jsonl")], "subagents", "*.jsonl")):
        eta = time.time() - os.path.getmtime(s)
        if eta >= SOTTOAGENTE_DUBBIO_S:
            continue
        try:  # <agente>.meta.json ha "finished": true a lavoro concluso (visto 12/11 23:17): segnale più sicuro
            with open(s[:-len(".jsonl")] + ".meta.json", encoding="utf-8") as h:
                if json.load(h).get("finished") is True:
                    continue
        except (OSError, ValueError):
            pass
        ultima = None
        try:
            with open(s, "rb") as h:
                h.seek(max(0, os.path.getsize(s) - 65536))
                for r in h.read().decode("utf-8", "replace").splitlines():
                    try:
                        d = json.loads(r)
                    except ValueError:
                        continue
                    if d.get("type") in ("user", "assistant"):
                        ultima = d
        except OSError:
            continue
        m = (ultima or {}).get("message") or {}
        if ultima and ultima.get("type") == "assistant" and isinstance(m, dict) and m.get("stop_reason") == "end_turn":
            continue
        nome = os.path.basename(s)[:-len(".jsonl")]
        fine = notifiche_fine(f) if fine is None else fine  # il padre si legge solo se serve, una volta
        q = _quando(ultima) if ultima else None
        if q is not None and fine.get(nome[len("agent-"):] if nome.startswith("agent-") else nome, 0) >= q:
            continue
        (vivi if eta < SOTTOAGENTE_VIVO_S else dubbi).append(f"{nome} ({int(eta)} s)")
    return vivi, dubbi


def figli_lavoro(pid):
    """Processi figli della sessione che sono lavoro in sottofondo (comandi della shell, Monitor…), esclusi i fissi
    (caffeinate, server MCP, LSP). Con uno di questi vivo /exit apre «Background work is running» (bug 12/11)."""
    try:
        out = subprocess.run(["pgrep", "-lP", str(pid)], capture_output=True, text=True, timeout=5).stdout
    except subprocess.SubprocessError:
        return ["pgrep non risponde"]
    figli = []
    for riga in out.splitlines():
        p, _, nome = riga.strip().partition(" ")
        if nome and not e_normale(nome):
            try:  # pgrep -l gives only «sh»: the full command tells Claude Code's own git apart (12/12)
                cmd = subprocess.run(["ps", "-o", "command=", "-p", p], capture_output=True, text=True, timeout=5).stdout.strip()
            except subprocess.SubprocessError:
                cmd = ""
            if e_git_interno(cmd) or e_mcp(cmd):
                continue
            figli.append(f"{nome} {p}")
    return figli


def g_sottofondo(nome, tty, uscita):
    """Rossa se la sessione ha sotto-agenti vivi o dubbi (sempre) o, prima di /exit, comandi in sottofondo vivi."""
    s = sessione(nome)
    if isinstance(s, Exception):
        return f"claude agents non risponde ({s})"
    for x in s:
        if tty_di(x["pid"]) != tty_corto(tty):
            continue
        vivi, dubbi = sottoagenti(x.get("sessionId"))
        if vivi:
            return f"{nome} ha sotto-agenti vivi: {', '.join(vivi)}"
        if dubbi:
            return f"{nome} ha sotto-agenti forse vivi (non conclusi): {', '.join(dubbi)} — nel dubbio niente riavvio"
        if uscita:
            f = figli_lavoro(x["pid"])
            if f:
                return f"{nome} ha lavoro in sottofondo ({', '.join(f)}): /exit aprirebbe «Background work is running» — prima TaskStop"
    return None


def g_ferma(nome, tty, dopo_clear=False):
    s = sessione(nome)
    if isinstance(s, Exception):
        return f"claude agents non risponde ({s})"
    su_tty = [x for x in s if tty_di(x["pid"]) == tty_corto(tty)]
    if not su_tty:
        dove = ", ".join(tty_di(x["pid"]) or "?" for x in s) or "nessuna"
        return f"nessuna sessione {nome} su {tty_corto(tty)} (trovate su: {dove})"
    for x in su_tty:
        if x.get("status") == "idle":
            continue
        # busy: claude agents lo dice anche da ferma se un comando in sottofondo è vivo → decide la trascrizione
        ok, perche = turno_finito(x.get("sessionId"), dopo_clear)
        if not ok:
            return f"{nome} sta lavorando (status {x.get('status')}; {perche}): niente invio"
    return None


def g_blocco(tty):
    p = os.path.join(BLOCCHI, tty_corto(tty) + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            prima = json.load(f)
        eta = time.time() - prima.get("t", 0)
        pid = prima.get("pid")
        if pid and pid != os.getpid() and not prima.get("ok") and not vivo(pid):
            return None  # 23/11: riavvio precedente finito senza riuscire (FALLITO, rifiutato): niente attesa di 300 s
        if eta < BLOCCO_S:
            return f"già un riavvio su {tty_corto(tty)} {int(eta)} s fa ({prima.get('nome')}): aspetta {BLOCCO_S} s"
    except (OSError, ValueError):
        pass
    return None


def blocca(tty, nome):
    os.makedirs(BLOCCHI, exist_ok=True)
    with open(os.path.join(BLOCCHI, tty_corto(tty) + ".json"), "w", encoding="utf-8") as f:
        json.dump({"t": time.time(), "ora": ora(), "nome": nome, "pid": os.getpid()}, f)


def blocco_ok(tty):
    """Riavvio verificato: il blocco resta per BLOCCO_S anche dopo l'uscita del processo (regola c, un riavvio ogni 5 min)."""
    p = os.path.join(BLOCCHI, tty_corto(tty) + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            b = json.load(f)
        b["ok"] = True
        with open(p, "w", encoding="utf-8") as f:
            json.dump(b, f)
    except (OSError, ValueError):
        pass


def vivo(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


def sblocca(tty, perche):
    try:
        os.remove(os.path.join(BLOCCHI, tty_corto(tty) + ".json"))
        registra(f"SBLOCCATO {tty_corto(tty)}: {perche}")
    except OSError:
        pass


def antenati():
    pids, p = set(), os.getpid()
    while p > 1 and p not in pids:
        pids.add(p)
        try:
            p = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(p)], capture_output=True, text=True, timeout=5).stdout.strip() or 0)
        except (ValueError, subprocess.SubprocessError):
            break
    return pids


def e_riavvio(cmd):
    """Vero solo se il processo È riavvia.py/riavvia.sh (interprete + script, o lo script stesso), non una shell
    genitrice che lo nomina nella riga di comando (zsh -c «… riavvia.py … ttys001»: bloccò 6 min il SUP il 13/11 19:40)."""
    p = cmd.split()
    if not p:
        return False
    if p[0].endswith(("riavvia.py", "riavvia.sh")):
        return True
    base = os.path.basename(p[0]).lower()
    if not (base.startswith("python") or base in ("bash", "sh")):
        return False
    script = next((x for x in p[1:] if not x.startswith("-")), "")
    return script.endswith(("riavvia.py", "riavvia.sh"))


assert e_riavvio("/opt/homebrew/bin/python3 /x/tools/riavvia.py --sup --attendi 3 /dev/ttys001")
assert e_riavvio("/Library/Frameworks/Python.framework/Versions/3.15/Resources/Python.app/Contents/MacOS/Python -u /x/riavvia.py ttys001")
assert e_riavvio("/bin/bash /tmp/riavvia.sh ttys001")
assert not e_riavvio("/bin/zsh -c source /x/snap.sh && python3 /x/riavvia.py --sup ttys001")
assert not e_riavvio("grep riavvia.py ttys001")


def g_altri(tty):
    try:
        ps = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    except subprocess.SubprocessError:
        return "ps non risponde"
    miei, t = antenati(), tty_corto(tty)
    for riga in ps.splitlines():
        pid, _, cmd = riga.strip().partition(" ")
        if not pid.isdigit() or int(pid) in miei:
            continue
        if e_riavvio(cmd) and (f"/dev/{t}" in cmd or f" {t}" in cmd):
            return f"altro riavvio in attesa per {t}: pid {pid}"
    return None


def altro_in_corso(tty):
    """Pid di un altro riavvia.py per lo stesso tty partito PRIMA di questo (None se nessuno, o partiti nello stesso
    secondo: allora aspettano tutti e due come prima, uno esce col blocco)."""
    m = re.search(r"pid (\d+)", g_altri(tty) or "")
    if not m:
        return None
    lui, io = avvio_pid(int(m.group(1))), avvio_pid(os.getpid())
    return int(m.group(1)) if lui is not None and io is not None and lui < io - 1 else None


def sid_su(nome, tty):
    """Id della sessione NOME su quel tty (None se non c'è o claude agents non risponde)."""
    s = sessione(nome)
    if isinstance(s, Exception):
        return None
    return next((x.get("sessionId") for x in s if tty_di(x["pid"]) == tty_corto(tty)), None)


GIA_FATTO = "riavvio già fatto"


def riavviato_dopo(nome, tty, t0):
    """Ultima riga RIAVVIATO di NOME su quel tty scritta in riavvii.log dopo t0 (un altro riavvia.py ha già riavviato)."""
    dal = datetime.datetime.fromtimestamp(t0).strftime("%Y-%m-%d %H:%M:%S")  # datetime: time può essere finto nei test
    chiave = f" RIAVVIATO {nome} {tty_corto(tty)}:"
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            righe = f.readlines()[-3000:]
    except OSError:
        return None
    return next((l.strip() for l in reversed(righe) if chiave in l and l[:19] >= dal), None)


def riavvii_recenti(nome):
    """Ore (AAAA-MM-GG HH:MM:SS) dei riavvii verificati di NOME negli ultimi FRENO_S secondi, qualunque tty."""
    dal = datetime.datetime.fromtimestamp(time.time() - FRENO_S).strftime("%Y-%m-%d %H:%M:%S")
    chiave = f" RIAVVIATO {nome} "
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            righe = f.readlines()[-3000:]
    except OSError:
        return []
    return [l[:19] for l in righe if chiave in l and ": verificato" in l and l[:19] >= dal]


def nota_fresca(nome):
    """NOME.md c'è, è un file vero (non un collegamento alla .letta) e ha al massimo NOTA_MAX_S secondi."""
    p = os.path.join(PASSAGGI, f"{nome}.md")
    if os.path.islink(p) or not os.path.isfile(p):
        return False
    return time.time() - os.path.getmtime(p) <= NOTA_MAX_S


def g_freno(nome, solo_tetto=False):
    """Freno: NOME riavviato (verificato) già FRENO_N volte negli ultimi FRENO_S secondi → motivo, altrimenti None.
    Eccezione: nota di passaggio fresca (nota_fresca), salvo FRENO_TETTO raggiunto. solo_tetto: guarda solo il tetto
    (al lancio con --attendi, quando la nota può ancora arrivare)."""
    if FRENO_N <= 0:
        return None
    fatti = riavvii_recenti(nome)
    if len(fatti) < FRENO_N:
        return None
    motivo = (f"{len(fatti)} riavvii verificati negli ultimi {FRENO_S // 60} min ({', '.join(x[11:16] for x in fatti)}): "
              f"qualcosa non va, lo guarda il coordinatore")
    if len(fatti) >= max(FRENO_TETTO, FRENO_N):
        return motivo + (f" (tetto {FRENO_TETTO}: vale anche con la nota fresca)" if FRENO_TETTO > FRENO_N else "")
    if solo_tetto or nota_fresca(nome):
        return None
    return motivo


def frena(nome, tty, solo_tetto=False):
    m = g_freno(nome, solo_tetto)
    if m:
        registra(f"FRENO {nome} {tty_corto(tty)}: {m}")
        esci(f"NIENTE RIAVVIO di {nome} (freno): {m}", 10)
    if not solo_tetto and FRENO_N > 0:
        n = len(riavvii_recenti(nome))
        if n >= FRENO_N:
            registra(f"FRENO SALTATO {nome} {tty_corto(tty)}: nota fresca ({n} riavvii verificati negli ultimi "
                     f"{FRENO_S // 60} min, tetto {FRENO_TETTO})")


def riavviato_prima(nome, tty, t0):
    """Riavvio già fatto POCO PRIMA del lancio (15/11 SPLICE: la guardia riavvia alle 18:57:28, il riavvia.py del
    coordinatore parte alle 19:00:20 e aspetta 3 min una nota che non arriverà). Vero se: NOME.md assente, riga
    RIAVVIATO NOME su quel tty negli ultimi NOTA_MAX_S prima del lancio, e la sessione ora su quel tty è quella nuova
    di quella riga. → motivo GIA_FATTO o None."""
    if os.path.exists(os.path.join(PASSAGGI, f"{nome}.md")):
        return None
    dal = datetime.datetime.fromtimestamp(t0 - NOTA_MAX_S).strftime("%Y-%m-%d %H:%M:%S")
    chiave = f" RIAVVIATO {nome} {tty_corto(tty)}:"
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            righe = f.readlines()[-3000:]
    except OSError:
        return None
    riga = next((l.strip() for l in reversed(righe) if chiave in l), None)
    if not riga or riga[:19] < dal or "→ " not in riga:
        return None
    nuovo = riga.split("→ ", 1)[1][:8]
    sid = sid_su(nome, tty)
    if not (sid and len(nuovo) == 8 and sid.startswith(nuovo)):
        return None
    return f"{GIA_FATTO} prima del lancio ({riga[:19]}, sessione {nuovo} su {tty_corto(tty)}, nota {nome}.md già letta)"


def avvio_pid(pid):
    """Epoca di partenza del processo (None se non si sa). Orologio vero: confrontata solo con t0 vero."""
    try:
        e = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return None
    if not e:
        return None
    giorni, _, resto = e.rpartition("-")
    s = 0
    for x in resto.split(":"):
        s = s * 60 + int(x)
    return datetime.datetime.now().timestamp() - s - int(giorni or 0) * 86400


def superato(nome, tty, sid0, t0):
    """L'attesa non serve più: la nota è già stata letta da un /riparti dopo la partenza (NOME.letta.md più nuova)
    o su quel tty gira una sessione NOME diversa da quella di partenza. Senza, un'attesa vecchia resta viva fino alla
    scadenza. Sessione diversa (15/11): se dopo t0 c'è un RIAVVIATO nel log, la nota letta o un processo partito dopo
    t0 è lo stesso agente riavviato (da un altro riavvia.py o da sé) → GIA_FATTO; altrimenti è un'altra sessione.
    Prima diceva sempre «altra sessione»: falso «NIENTE RIAVVIO» con due riavvia.py sulla stessa scheda."""
    letta = os.path.join(PASSAGGI, f"{nome}.letta.md")
    letta_dopo = os.path.exists(letta) and os.path.getmtime(letta) > t0
    if not os.path.exists(os.path.join(PASSAGGI, f"{nome}.md")) and letta_dopo:
        return f"{GIA_FATTO}: nota {nome}.md letta dopo la partenza"
    s = sessione(nome)
    x = None if isinstance(s, Exception) else next((y for y in s if tty_di(y["pid"]) == tty_corto(tty)), None)
    sid = x and x.get("sessionId")
    if not (sid0 and sid and sid != sid0):
        return None
    riga = riavviato_dopo(nome, tty, t0)
    if riga:
        return f"{GIA_FATTO} da un altro riavvio ({riga[20:][:120]})"
    if letta_dopo:
        return f"{GIA_FATTO}: sessione nuova {sid[:8]} e nota {nome}.letta.md dopo la partenza"
    avvio = avvio_pid(x["pid"])
    if avvio is not None and avvio > t0:
        return f"{GIA_FATTO}: sessione {nome} ripartita dopo la partenza (pid {x['pid']}, sessione {sid[:8]})"
    return f"su {tty_corto(tty)} gira già un'altra sessione {nome} ({sid[:8]}, nessun riavvio dopo la partenza)"


def guardie(nome, tty, *, nota=True, t0=None, uscita=False):
    for g in ([lambda: g_nota(nome, t0)] if nota else []) + [lambda: g_ferma(nome, tty), lambda: g_sottofondo(nome, tty, uscita),
                                                             lambda: g_blocco(tty), lambda: g_altri(tty)]:
        motivo = g()
        if motivo:
            return motivo
    return None


def scrivi(tty, testo, prova, svuota=0):
    """do script nella scheda: SVUOTA×svuota, poi testo, poi invio (l'invio lo aggiunge Terminal)."""
    if prova:
        print(f"  (prova) scriverei in {tty_corto(tty)}: {testo}")
        return True
    global SCRITTO
    try:
        r = subprocess.run(["osascript", *[x for riga in APPLESCRIPT for x in ("-e", riga)], "/dev/" + tty_corto(tty),
                            SVUOTA * svuota + testo], capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        registra(f"{tty_corto(tty)}: Terminal non risponde da 15 s (do script {testo[-40:]!r} senza risposta)")
        raise TerminalMuto(f"Terminal non risponde da 15 s su {tty_corto(tty)}")
    ok = r.stdout.strip() == "ok"
    SCRITTO = SCRITTO or ok
    registra(f"{tty_corto(tty)} ← {testo!r}: {r.stdout.strip() or r.stderr.strip()}")
    return ok


LEGGI_SCHEDA = [
    "on run argv",
    'tell application "Terminal"',
    "repeat with w in windows",
    "repeat with t in tabs of w",
    "if tty of t is (item 1 of argv) and (count of processes of t) > 0 then",  # 22/12: schede morte «[Processo completato]» con tty riusato
    "set c to history of t",
    "return c",
    "end if",
    "end repeat",
    "end repeat",
    "end tell",
    'return ""',
    "end run",
]


def leggi_schermo(tty):
    """Righe della storia della scheda (lista vuota se non si legge)."""
    try:
        r = subprocess.run(["osascript", *[x for riga in LEGGI_SCHEDA for x in ("-e", riga)], "/dev/" + tty_corto(tty)],
                           capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        registra(f"{tty_corto(tty)}: Terminal non risponde da 15 s (lettura dello schermo)")
        return []
    except subprocess.SubprocessError:
        return []
    return r.stdout.splitlines()


def leggi_casella(tty):
    """Righe della casella d'ingresso come appaiono ora sullo schermo della scheda (None se non si legge):
    dall'ultima riga che comincia con «❯» fino al bordo «───» sotto."""
    righe = leggi_schermo(tty)
    inizio = max((i for i, l in enumerate(righe) if l.startswith("❯")), default=None)
    if inizio is None:
        return None
    casella = [righe[inizio][1:]]
    for l in righe[inizio + 1:]:
        if l.startswith("──"):
            return casella
        casella.append(l)
    return None


def casella_col_segno(casella):
    """True se nella casella c'è solo il segno (più righe vuote): tutto quello che c'era prima è stato cancellato."""
    return bool(casella) and casella[0].strip() == SEGNO and not any(l.strip() for l in casella[1:])


def pulisci(tty, prova):
    """Svuota la casella e lo dimostra: blocco corto Ctrl-K/Ctrl-U ×8 + segno + «\\» (l'invio di do script diventa
    a capo, non manda), poi lettura dello schermo. Fino a 4 blocchi (8 righe di avanzo l'uno). Non manda niente."""
    if prova:
        print(f"  (prova) svuoterei la casella di {tty_corto(tty)}")
        return True
    for _ in range(4):
        if not scrivi(tty, SEGNO + "\\", prova, svuota=8):
            return False
        time.sleep(0.8)
        if casella_col_segno(leggi_casella(tty)):
            return True
    return False


def comando(tty, testo, prova):
    """Casella svuotata e verificata, poi il comando DA SOLO (il segno e l'a capo si cancellano nello stesso blocco)."""
    if not pulisci(tty, prova):
        registra(f"{tty_corto(tty)}: casella non svuotata (segno non visto sullo schermo): {testo!r} NON mandato")
        return False
    return scrivi(tty, testo, prova, svuota=8)  # 8 coppie: cancella anche ciò che qualcuno scrive fra lettura e invio


def voci_di(sid):
    f = trascrizione(sid)
    if not f:
        return []
    out = []
    with open(f, encoding="utf-8", errors="replace") as h:
        for r in h:
            try:
                out.append(json.loads(r))
            except ValueError:
                continue
    return out


def _quando(d):
    try:
        from datetime import datetime
        return datetime.fromisoformat(d.get("timestamp", "").replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def esito_comando(sid, nome_cmd, t_invio, testo=None):
    """Nella trascrizione sid, dopo t_invio: 'ok' se c'è <command-name>/nome_cmd</command-name>, 'messaggio:<testo>' se
    il testo del comando è arrivato come messaggio normale (il guasto delle 19:40), None se niente ancora."""
    for d in voci_di(sid):
        if d.get("type") != "user":
            continue
        q = _quando(d)
        if q is not None and q < t_invio - 2:
            continue
        c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
        if isinstance(c, list):
            c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
        if not isinstance(c, str):
            continue
        if f"<command-name>/{nome_cmd}</command-name>" in c:
            return "ok"
        if c.rstrip().endswith(testo or f"/{nome_cmd}") and not c.lstrip().startswith("<"):  # «avanzo/clear»
            return "messaggio:" + c[:80]
    return None


def occupata(nome, tty):
    s = sessione(nome)
    if isinstance(s, Exception):
        return True
    return any(x.get("status") not in ("idle", None) for x in s if tty_di(x["pid"]) == tty_corto(tty))


def attendi_clear(nome, tty, sid0, t_invio):
    """(sid nuovo, None) se il /clear è partito davvero; (None, motivo) se no. Aspetta finché la sessione è occupata
    (il /clear resta in coda e parte a fine turno), poi 20 s di sessione ferma senza segni = non partito."""
    fine, ferma_da = time.time() + ATTESA_OCCUPATA_S, None
    while time.time() < fine:
        time.sleep(2)
        sid = sid_su(nome, tty)
        if sid and sid != sid0 and esito_comando(sid, "clear", t_invio) == "ok":
            return sid, None
        guasto = esito_comando(sid0, "clear", t_invio, "/clear")
        if guasto and guasto.startswith("messaggio:"):
            return None, f"/clear arrivato come messaggio normale ({guasto[10:]!r}): contesto NON svuotato"
        if occupata(nome, tty):
            ferma_da = None
            continue
        ferma_da = ferma_da or time.time()
        if time.time() - ferma_da >= 20:
            return None, f"sessione ferma, sessionId ancora {(sid or '?')[:8]}: /clear non partito"
    return None, f"dopo {ATTESA_OCCUPATA_S} s nessun /clear partito"


def attendi_comando(nome, tty, sid, nome_cmd, t_invio, testo=None):
    """None se /nome_cmd è partito come comando nella sessione sid, altrimenti il motivo (stessa attesa di sopra)."""
    fine, ferma_da = time.time() + ATTESA_OCCUPATA_S, None
    while time.time() < fine:
        time.sleep(2)
        e = esito_comando(sid, nome_cmd, t_invio, testo)
        if e == "ok":
            return None
        if e:
            return f"/{nome_cmd} arrivato come messaggio normale ({e[10:]!r})"
        if occupata(nome, tty):
            ferma_da = None
            continue
        ferma_da = ferma_da or time.time()
        if time.time() - ferma_da >= 20:
            return f"/{nome_cmd} non visto nella trascrizione {sid[:8]}"
    return f"dopo {ATTESA_OCCUPATA_S} s /{nome_cmd} non visto"


def attendi_ferma(nome, tty, dopo_clear, secondi):
    """Aspetta che la sessione sia ferma. Ogni CAMBIO di motivo va nel log con l'ora (debito 12/11 20:21: senza, i
    21 s persi dopo /clear non avevano spiegazione). Dopo /clear si ricontrolla ogni secondo, prima ogni 5."""
    motivo, prima, t_in = None, None, time.time()
    fine = t_in + secondi
    while time.time() < fine:
        motivo = g_ferma(nome, tty, dopo_clear=dopo_clear)
        if not motivo:
            if prima:
                registra(f"FERMA {nome} {tty_corto(tty)} dopo {time.time() - t_in:.1f} s")
            return None
        tipo = "".join(c for c in motivo if not c.isdigit())
        if tipo != prima:
            registra(f"ATTESA {'DOPO /clear ' if dopo_clear else ''}{nome} {tty_corto(tty)}: {motivo}")
            prima = tipo
        time.sleep(1 if dopo_clear else 5)
    return motivo or "tempo scaduto"


def claude_su(tty):
    try:
        out = subprocess.run(["ps", "-t", tty_corto(tty), "-o", "command="], capture_output=True, text=True, timeout=5).stdout
    except subprocess.SubprocessError:
        return True
    return any(l.strip().startswith("claude") for l in out.splitlines())


def esci(msg, codice):
    print(msg, file=sys.stderr if codice else sys.stdout)
    sys.exit(codice)


def main(a):
    if len(a) < 2 or a[0] in ("-h", "--help"):
        esci(__doc__, 0 if a else 1)
    prova, sup, ferma = "--prova" in a, "--sup" in a, "--senza-ferma" not in a
    attendi = 0
    if "--attendi" in a:
        i = a.index("--attendi")
        attendi = float(a[i + 1])
        del a[i:i + 2]
    modello = None
    if "--model" in a:
        i = a.index("--model")
        modello = a[i + 1] if i + 1 < len(a) else ""
        del a[i:i + 2]
        if not valido_modello(modello):
            esci(f"--model: nome di modello non valido ({modello!r})", 1)
        if sup:
            esci("--model non vale con --sup (il SUP fa /clear e resta sullo stesso modello)", 1)
    prima_cmd, sid_atteso = None, None
    if "--prima" in a:
        i = a.index("--prima")
        try:
            prima_cmd = json.loads(a[i + 1])
        except (IndexError, ValueError):
            prima_cmd = None
        if not (isinstance(prima_cmd, list) and prima_cmd and all(isinstance(x, str) for x in prima_cmd)):
            esci("--prima: serve una lista JSON di argomenti", 1)
        del a[i:i + 2]
    if "--sid" in a:
        i = a.index("--sid")
        sid_atteso = a[i + 1] if i + 1 < len(a) else None
        del a[i:i + 2]
    a = [x for x in a if x not in ("--prova", "--sup", "--senza-ferma")]
    nome, tty = a[0].upper(), a[1]
    cartella = a[2] if len(a) > 2 else None
    if not sup and not cartella:
        esci("manca CARTELLA (per il SUP: --sup)", 1)
    # SUPERAGENTE-2 (12/12, SUP-2): il SUP di riserva si riavvia come il SUP (stanotte lo ha riavviato a mano il Dottore)
    if sup and nome not in ("SUPERAGENTE", "SUPERAGENTE-2") and not (os.environ.get("RIAVVIA_PROVA") == "1" and nome.startswith("PROVA-")):
        esci("--sup solo con SUPERAGENTE o SUPERAGENTE-2 (o con RIAVVIA_PROVA=1 su una sessione PROVA-…)", 1)
    if modello and not prova:  # subito, prima dell'attesa: un riavvio della guardia in contemporanea la legge già
        fissa_preferenza(nome, None if modello == "auto" else modello)
    if modello == "auto":
        modello = None

    frena(nome, tty, solo_tetto=bool(attendi))  # con --attendi la nota può arrivare durante l'attesa
    t0 = time.time()
    fine = t0 + attendi * 60
    sid0 = sid_atteso or (sid_su(nome, tty) if attendi else None)
    if sid_atteso:  # tentativo ripetuto: fra un tentativo e l'altro la sessione può essere stata sostituita
        oltre = superato(nome, tty, sid0, t0)
        if oltre:
            registra(f"SUPERATO {nome} {tty_corto(tty)}: {oltre}")
            esci(f"NIENTE RIAVVIO di {nome}: {oltre}", 3)
    prima = None
    while True:
        altro = altro_in_corso(tty) if attendi else None
        if altro:  # 23/11: guardia + SUP sullo stesso tty, il secondo aspettava 300 s per niente
            registra(f"GIÀ IN CORSO {nome} {tty_corto(tty)}: riavvia.py pid {altro} partito prima")
            esci(f"RIAVVIO GIÀ IN CORSO di {nome}: se ne occupa riavvia.py pid {altro}", 3)
        motivo = guardie(nome, tty, t0=t0, uscita=not sup and not ferma)  # con il passo h i figli li ferma la sessione
        tipo = "".join(c for c in (motivo or "") if not c.isdigit())  # «scritta 8 s fa» e «19 s fa» = stessa guardia
        if attendi and tipo != prima:  # ogni cambio di guardia nel log, con l'ora
            registra(f"ATTESA {nome} {tty_corto(tty)}: {motivo or 'guardie verdi'}")
            prima = tipo
        if not motivo:
            break
        oltre = riavviato_prima(nome, tty, t0) or (attendi and superato(nome, tty, sid0, t0))
        if oltre:
            registra(f"SUPERATO {nome} {tty_corto(tty)}: {oltre}")
            esci(f"{'RIAVVIO GIÀ FATTO' if oltre.startswith(GIA_FATTO) else 'NIENTE RIAVVIO'} di {nome}: {oltre}", 3)
        if time.time() >= fine:
            registra(f"RIFIUTATO {nome} {tty_corto(tty)}: {motivo}")
            esci(f"NIENTE RIAVVIO di {nome}: {motivo}", 2)
        time.sleep(10)

    if attendi:
        frena(nome, tty)
    if prima_cmd and not prova:
        lancia_prima(nome, tty, prima_cmd)
        motivo = guardie(nome, tty, t0=t0, uscita=not sup and not ferma)  # può aver preso qualche secondo
        if motivo:
            registra(f"RIFIUTATO {nome} {tty_corto(tty)}: dopo --prima {motivo}")
            esci(f"NIENTE RIAVVIO di {nome}: {motivo}", 2)
    if not prova:
        blocca(tty, nome)
    try:
        esegui(nome, tty, cartella, sup, prova, ferma, modello)
    except TerminalMuto as e:
        registra(f"FALLITO {nome} {tty_corto(tty)}: {e}")
        esci(f"RIAVVIO NON FATTO di {nome}: {e}. Riprova più tardi (blocco tolto se niente era stato scritto)", 7)
    finally:
        if not prova and not SCRITTO:
            sblocca(tty, f"riavvio di {nome} finito senza aver scritto niente nella scheda")


def lancia_prima(nome, tty, comando_prima):
    """Comando di --prima, a guardie verdi e prima di FERMA (es. la pausa della coda messaggi). Se fallisce si scrive
    nel log e il riavvio va avanti: è un contorno, non una guardia."""
    try:
        r = subprocess.run(comando_prima, capture_output=True, text=True, timeout=90)
        esito = f"rc={r.returncode}" + ("" if r.returncode == 0 else f" {(r.stdout + r.stderr).strip()[-200:]}")
    except (subprocess.SubprocessError, OSError) as e:
        esito = f"non riuscito ({e})"
    registra(f"PRIMA {nome} {tty_corto(tty)}: {esito}")


def istruzioni_ferma(sup):
    """Con --sup (/clear, stesso processo) i cron NON si cancellano: sopravvivono al /clear e la sessione nuova li
    ritrova con CronList (13/11 22:37: FERMA aveva cancellato i 3 cron del SUP, ricreati a mano)."""
    if not sup:
        return ISTRUZIONI_FERMA
    return (ISTRUZIONI_FERMA.replace("1. CronList, poi CronDelete di ogni cron.", "1. I cron NON si toccano (sopravvivono al /clear).")
            .replace("(`cron <id> <descrizione>` / `task <id> <descrizione>`)", "(`task <id> <descrizione>`)"))


def testo_ferma(nome):
    """Messaggio di FERMA col nome della sessione: il .pronto non dipende più dalla nota (24/11 PROVA-RITENTO: chi non
    l'aveva scritta non sapeva il nome, FALLITO dopo 180 s). Il nome sta in fondo: rileggi.py riconosce l'inizio."""
    testo = f"{TESTO_FERMA} {nome}"
    return testo if len(testo) <= TESTO_FERMA_MAX else TESTO_FERMA


def ferma_tutto(nome, tty, prova, sup=False):
    """Passo h: la sessione ferma i suoi task e cron e lo scrive in NOME.pronto. → None se fatto, altrimenti il motivo."""
    pronto = os.path.join(PASSAGGI, f"{nome}.pronto")
    if prova:
        print(f"  (prova) scriverei {testo_ferma(nome)!r} e aspetterei {pronto}")
        return None
    try:  # 23/11 VISIBILITA: .pronto «fine» delle 14:02 già lì, l'agente l'ha letto, era uguale e non l'ha riscritto →
        os.remove(pronto)  # mtime vecchio, FALLITO dopo 180 s. Tolto prima di FERMA, il file nuovo si vede di sicuro.
    except OSError:
        pass
    with open(FERMA_MD, "w", encoding="utf-8") as f:
        f.write(istruzioni_ferma(sup))
    t_invio = time.time()
    if not comando(tty, testo_ferma(nome), prova):
        return "casella non svuotata: FERMA non mandato"
    time.sleep(1.5)
    casella = leggi_casella(tty)
    if casella and any(l.strip() for l in casella):  # preso come incolla: l'invio non è partito
        registra(f"{tty_corto(tty)}: FERMA ancora nella casella, mando l'invio")
        scrivi(tty, "", prova)
    fine = t_invio + FERMA_S
    while time.time() < fine:
        time.sleep(2)
        if os.path.exists(pronto) and os.path.getmtime(pronto) >= t_invio - 1:
            with open(pronto, encoding="utf-8", errors="replace") as f:
                elenco = " | ".join(l.strip() for l in f if l.strip())
            registra(f"FERMA OK {nome} {tty_corto(tty)}: {elenco[:300]}")
            m = attendi_ferma(nome, tty, False, 120)
            return f"{nome}.pronto scritto ma la sessione non si ferma: {m}" if m else None
    return f"dopo {FERMA_S} s nessun {nome}.pronto"


def chiudi_doppioni(nome, tty):
    """Passo i. → None se nessun doppione resta, altrimenti il motivo."""
    s = sessione(nome)
    if isinstance(s, Exception):
        return f"claude agents non risponde ({s}): doppioni non controllati"
    altri = [x for x in s if tty_di(x["pid"]) != tty_corto(tty)]
    if not altri:
        return None
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import doppia  # noqa: E402
    restano = []
    for x in altri:
        t = tty_di(x["pid"]) or "?"
        if x.get("status") != "idle":
            restano.append(f"{x.get('name')} pid {x['pid']} su {t} occupata: non chiusa")
            continue
        ok, msg = doppia.chiudi(t)
        registra(f"DOPPIONE {x.get('name')} pid {x['pid']} su {t}: {msg}")
        if not ok:
            restano.append(f"{x.get('name')} su {t}: {msg}")
    if restano:
        return "; ".join(restano)
    time.sleep(20)
    vivi = [x for x in altri if tty_di(x["pid"])]
    return ("doppioni ancora vivi dopo la chiusura: " + ", ".join(str(x["pid"]) for x in vivi)) if vivi else None


def esegui(nome, tty, cartella, sup, prova, ferma=True, modello=None):
    if ferma:
        m = ferma_tutto(nome, tty, prova, sup)
        if m:
            registra(f"FALLITO {nome} {tty_corto(tty)}: passo h — {m}")
            esci(f"NIENTE RIAVVIO di {nome}: {m}", 8)
        if not prova:
            s = sessione(nome)
            pid = next((x["pid"] for x in s if tty_di(x["pid"]) == tty_corto(tty)), None) if isinstance(s, list) else None
            rimasti = figli_lavoro(pid) if pid else []
            if rimasti and not sup:
                registra(f"FALLITO {nome} {tty_corto(tty)}: dopo FERMA restano in sottofondo {', '.join(rimasti)}")
                esci(f"NIENTE RIAVVIO di {nome}: dopo FERMA restano in sottofondo {', '.join(rimasti)}", 8)
            if rimasti:
                registra(f"VIVI DOPO FERMA {nome} {tty_corto(tty)}: {', '.join(rimasti)} (il /clear li lascia: li segnala vivi.py --hook)")
            m = g_sottofondo(nome, tty, False)
            if m:
                esci(f"NIENTE RIAVVIO di {nome}: {m}", 2)
    if sup:
        riparti = f"/riparti {nome.lower()}"
        if prova:
            comando(tty, "/clear", prova)
            comando(tty, riparti, prova)
            esci(f"{nome}: prova, niente scritto", 0)
        sid0, sid1, perche = sid_su(nome, tty), None, None
        for n in (1, 2):
            if n == 2:  # nuovo tentativo solo a sessione ferma e ancora sul contesto vecchio
                m = attendi_ferma(nome, tty, False, 300)
                if m:
                    perche = f"{perche}; secondo tentativo non fatto: {m}"
                    break
            t_invio = time.time()
            if not comando(tty, "/clear", prova):
                perche = "casella non svuotata o scheda non trovata"
                continue
            sid1, perche = attendi_clear(nome, tty, sid0, t_invio)
            if sid1:
                break
            registra(f"CLEAR NON RIUSCITO {nome} {tty_corto(tty)} (tentativo {n}): {perche}")
        if not sid1:
            registra(f"FALLITO {nome} {tty_corto(tty)}: /clear non partito ({perche}); /riparti NON mandato")
            esci(f"RIAVVIO FALLITO di {nome}: /clear non partito ({perche}). /riparti non mandato: contesto vecchio.", 4)
        registra(f"CLEAR OK {nome} {tty_corto(tty)}: sessione {(sid0 or '?')[:8]} → {sid1[:8]}")
        for n in (1, 2):
            motivo = attendi_ferma(nome, tty, True, 300)
            if motivo:
                registra(f"DOPO /clear {nome}: {motivo}")
                esci(f"/clear fatto, ma «/riparti» no: {motivo}", 5)  # 24/11: non 2 (2 = niente scritto, si può ritentare)
            if sid_su(nome, tty) != sid1:
                registra(f"DOPO /clear {nome}: sessione cambiata ancora, /riparti non mandato")
                esci("/clear fatto, ma la sessione è cambiata di nuovo: /riparti non mandato", 5)
            t_invio = time.time()
            perche = "casella non svuotata" if not comando(tty, riparti, prova) else attendi_comando(nome, tty, sid1, "riparti", t_invio, riparti)
            if not perche:
                break
            registra(f"RIPARTI NON RIUSCITO {nome} {tty_corto(tty)} (tentativo {n}): {perche}")
        if perche:
            registra(f"FALLITO {nome} {tty_corto(tty)}: contesto svuotato ({sid1[:8]}) ma {riparti} non partito: {perche}")
            esci(f"RIAVVIO A METÀ di {nome}: contesto svuotato, ma {riparti} non partito ({perche})", 5)
        blocco_ok(tty)
        registra(f"RIAVVIATO {nome} {tty_corto(tty)}: verificato (/clear {(sid0 or '?')[:8]} → {sid1[:8]}, {riparti} partito)")
        esci(f"{nome} riavviato su {tty_corto(tty)} (verificato)", 0)

    sid0 = sid_su(nome, tty)
    if not comando(tty, "/exit", prova):
        esci("casella non svuotata o scheda non trovata: niente riavvio", 2)
    for _ in range(0 if prova else 15):
        time.sleep(1)
        if not claude_su(tty):
            break
    if not prova and claude_su(tty):
        # niente «2» alla cieca (il vecchio script lo scriveva: se la sessione era viva diventava un prompt)
        schermo = "\n".join(leggi_schermo(tty)[-30:])
        if "Background work is running" in schermo or "stop tasks" in schermo:
            # bug 12/11: la finestra resta aperta; un tasto qualunque (es. «3» scritto dopo) può chiudere la sessione
            registra(f"ANCORA VIVA {nome} {tty_corto(tty)} dopo /exit: finestra «Background work is running» aperta. "
                     "NON rispondere a caso: Esc nella scheda per tornare alla sessione, poi TaskStop e nuovo riavvio")
            esci(f"{nome}: /exit ha aperto «Background work is running» su {tty_corto(tty)}. Non scrivere niente: "
                 "Esc nella scheda, ferma i task in sottofondo, poi rilancia", 6)
        registra(f"ANCORA VIVA {nome} {tty_corto(tty)} dopo /exit")
        esci(f"{nome} ancora viva dopo /exit: guarda la scheda {tty_corto(tty)}", 6)
    q = cartella.replace("'", "'\\''")
    t_invio = time.time()
    extra = os.environ.get("RIAVVIA_EXTRA", "") if nome.startswith("PROVA-") else ""  # solo prove (--settings); --model vero: opzione
    fonte = "scelto da riga di comando" if modello else "preferenza NOME.modello"
    modello = modello or preferenza(nome)
    if modello:
        extra = " ".join(x for x in [_senza_model(extra), f"--model {modello}"] if x)
        registra(f"MODELLO {nome} {tty_corto(tty)}: --model {modello} ({fonte})")
    elif "--model" not in extra:
        mod = modello_di(sid0)
        if mod:
            extra = (extra + " " if extra else "") + f"--model {mod}"
        else:
            registra(f"MODELLO {nome} {tty_corto(tty)}: non letto dalla trascrizione ({sid0}): rilancio col predefinito")
    # Remote Control on at every relaunch (user 22/12): without it the restarted session disappears from the phone.
    # Grey suggestions off in agents' tabs (19/12): read from outside they look like text typed by the user.
    muti = "" if nome.upper().startswith("SUPERAGENTE") else "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false "
    scrivi(tty, f"cd '{q}' && {muti}claude -n {nome} --remote-control {nome} --disallowedTools=AskUserQuestion,Workflow,ScheduleWakeup,ReportFindings,LSP,NotebookEdit{senza_artifact(nome)} {extra + ' ' if extra else ''}\"/riparti {nome}\"", prova)
    if prova:
        esci(f"{nome} riavviato su {tty_corto(tty)} (prova)", 0)
    sid1 = None
    for _ in range(30):  # la sessione nuova deve comparire su quel tty con la voce /riparti
        time.sleep(2)
        sid1 = sid_su(nome, tty)
        if sid1 and sid1 != sid0 and esito_comando(sid1, "riparti", t_invio) == "ok":
            blocco_ok(tty)
            registra(f"RIAVVIATO {nome} {tty_corto(tty)}: verificato (sessione {(sid0 or '?')[:8]} → {sid1[:8]}, /riparti partito)")
            d = chiudi_doppioni(nome, tty)
            if d:
                registra(f"DOPPIONI {nome}: {d}")
                esci(f"{nome} riavviato su {tty_corto(tty)} (verificato), ma: {d}", 9)
            esci(f"{nome} riavviato su {tty_corto(tty)} (verificato)", 0)
    registra(f"FALLITO {nome} {tty_corto(tty)}: dopo 60 s nessuna sessione nuova con /riparti (sid {(sid1 or '?')[:8]})")
    esci(f"RIAVVIO NON VERIFICATO di {nome}: guarda la scheda {tty_corto(tty)}", 5)


if __name__ == "__main__":
    main(sys.argv[1:])
