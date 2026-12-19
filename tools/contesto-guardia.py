#!/usr/bin/env python3
"""Guardia del contesto: hook di Claude Code per sessioni con nome (coordinatore e agenti).

Eventi (in settings.json, stesso comando per tutti): UserPromptSubmit, PostToolUse, PreToolUse, Stop.

Coordinatore (nomi in `coordinatori`, ciascuno anche con «-2»: SUPERAGENTE-2), soglie 150/175/200K:
  >=150K  avviso una volta (poi ogni 30 min): finisci i lavori in corso, niente pausa; appena fermo /passaggio.
  >=175K  sollecito a ogni messaggio e ogni 5 min fra gli strumenti; a fine turno rimanda indietro una volta ogni 10 min.
  >=200K  blocco: PreToolUse nega tutto tranne gli strumenti del passaggio; a fine turno rimanda indietro una volta.
  Riavvio: a FINE TURNO (= sessione ferma), se la nota ~/.claude/passaggi/NOME.md e' fresca (< 10 min) l'hook lancia
  staccato riavvia.py NOME TTY --sup --attendi 3. A guardie verdi (--prima) si trascrivono nella nota i messaggi non
  letti e si mette in pausa la coda (sup.py pausa). Se il riavvio e' rifiutato la pausa si toglie (sup.py riprendi) e
  si ritenta da soli, senza aspettare un altro fine turno, fino a riavvio_max_s o finche' la nota e' fresca (24/11).
  Il coordinatore non lancia mai riavvia.py a turno aperto.
Agenti (soglie 150/200K; G1 B5, 13/11): avviso >=150K, sollecito >=200K; >=200K PreToolUse nega tutto tranne gli
  strumenti del passaggio e a fine turno, senza nota, rimanda indietro. Riavvio a FINE TURNO a qualunque K se: nota
  NOME.md fresca con «nome: NOME» nelle prime 6 righe, nessun lavoro in sottofondo vivo (vivi.py), sessione con tty. Lancia staccato
  riavvia.py NOME TTY CARTELLA --attendi 3 (senza --sup, niente pausa). Il riavvio tocca solo la sessione dell'hook.
Un solo riavvio per sessione: firma = mtime della nota OPPURE stessa sessione entro firma_s (default 15 min) OPPURE
  processo di riavvio ancora vivo (pid nella firma, solo entro riavvio_max_s + 2 min: oltre = pid riusato o appeso).
  riavvia.py ha un tempo massimo riavvio_max_s (default 30 min): scaduto = riavvio fallito (uscita 124). riavvia.py uscita 3 (sessione gia' sostituita) = esito buono:
  firma tenuta, niente «riprendi» (13/11 22:38: il FERMA di riavvia.py fa un turno in piu' -> secondo Stop -> doppio lancio).
Coordinatore in sottofondo (kind background) o con un tty che nessuna scheda di Terminal ha (12/12): niente riavvio,
  riga in riavvii_log «serve SUP-2», firma sulla nota (una riga sola per nota). Terminal muto = come prima.

Spegnimento d'emergenza: esiste il file `off_file` (default ~/.claude/consumo/contesto-guardia.off) oppure
CONTESTO_GUARDIA=0 -> l'hook esce subito senza fare nulla, senza toccare settings.json.
Configurazione: JSON in CG_CONFIG (default ~/.claude/consumo/contesto-guardia.json), tutte le chiavi facoltative.
Prova a mano: contesto-guardia.py --misura TRASCRIZIONE  -> nome e K, con i millisecondi.
"""
import json, os, re, subprocess, sys, time

HOME = os.path.expanduser("~")
QUI = os.path.dirname(os.path.abspath(__file__))
DEF = {
    "coordinatori": ["SUPERAGENTE"],
    "soglie_coordinatore": [150, 175, 200],
    "soglie_agente": [150, 200],
    "off_file": f"{HOME}/.claude/consumo/contesto-guardia.off",
    "stato_dir": f"{HOME}/.claude/consumo/contesto-guardia",
    "passaggi_dir": f"{HOME}/.claude/passaggi",
    "riavvia": os.path.join(QUI, "riavvia.py"),
    "sup_py": "",            # script della coda messaggi (comandi pausa/riprendi/trascrivi); vuoto = niente pausa
    "plancia_dati": "",      # PLANCIA_DATI per sup_py (solo nelle prove)
    "env_riavvio": {},       # variabili in piu' per riavvia.py (es. RIAVVIA_PROVA=1 nelle prove)
    "attendi_min": 3,
    "ritenta_s": 20,         # fra un rifiuto di riavvia.py e il tentativo dopo
    "nota_fresca_s": 600,
    "firma_s": 900,
    "riavvio_max_s": 1800,  # tempo massimo di riavvia.py (il più lungo visto: ~1050 s)
    "vivi": os.path.join(QUI, "vivi.py"),
    "riavvii_log": f"{HOME}/.claude/consumo/riavvii.log",
}
SKILL_OK = {"passaggio", "riparti"}
STRUMENTI_OK = {"Read", "Grep", "Glob", "LS", "TaskStop", "TaskList", "TaskGet", "TaskOutput", "CronList", "CronDelete",
                "SendMessage", "ListAgents", "ToolSearch"}
BASH_OK = {"git", "date", "ls", "cat", "head", "tail", "grep", "wc", "echo", "printf", "mkdir", "test", "[", "cd", "find",
           "sed", "awk", "sort", "uniq", "cut", "tr", "true", "mv", "cp", "touch", "pwd", "basename", "dirname", "stat"}
SCRIPT_OK = re.compile(r"(passaggi|sup|riavvia|contesti|stime|albero|controlla|cerca|contesto-guardia)\.py\b")


def cfg():
    c = dict(DEF)
    try:
        with open(os.environ.get("CG_CONFIG", f"{HOME}/.claude/consumo/contesto-guardia.json"), encoding="utf-8") as f:
            c.update(json.load(f))
    except (OSError, ValueError):
        pass
    if os.environ.get("CG_COORDINATORI"):
        c["coordinatori"] = os.environ["CG_COORDINATORI"].split(",")
    if os.environ.get("CG_SOGLIE"):  # solo prove: «20,25,30» per il coordinatore
        c["soglie_coordinatore"] = [int(x) for x in os.environ["CG_SOGLIE"].split(",")]
    return c


def leggi_coda(path, n=400_000):
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - n))
        return f.read().decode("utf-8", "ignore").splitlines()


def misura(path, nome_noto=""):
    """(nome, K): ultima usage con contesto > 0 (come contesti.py) e nome (customTitle/agentName) dalla trascrizione.
    Il nome: vince SEMPRE l'ultimo customTitle/agentName della coda (14/12, ordine SUP 2d834605: dopo /rename SUPERAGENTE-2 →
    SUPERAGENTE il nome salvato restava -2 e il riavvio cercava SUPERAGENTE-2.md). nome_noto solo se la coda non ne ha,
    poi la testa del file."""
    k, nome = None, ""
    try:
        righe = leggi_coda(path)
    except OSError:
        return nome_noto, 0
    for l in reversed(righe):
        if k is None and '"usage"' in l:
            try:
                u = json.loads(l).get("message", {}).get("usage") or {}
            except (ValueError, AttributeError):
                u = {}
            t = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            if t > 0:
                k = t // 1000
        if not nome:
            m = re.search(r'"(?:agentName|customTitle)":"([^"]+)"', l)
            if m:
                nome = m.group(1)
        if k is not None and nome:
            break
    nome = nome or nome_noto
    if not nome:
        try:
            with open(path, "rb") as f:
                m = re.search(rb'"(?:agentName|customTitle)":"([^"]+)"', f.read(65536))
            nome = m.group(1).decode() if m else ""
        except OSError:
            pass
    return nome, k or 0


def stato_path(c, sid):
    os.makedirs(c["stato_dir"], exist_ok=True)
    return os.path.join(c["stato_dir"], f"{sid}.json")


def leggi_stato(c, sid):
    try:
        with open(stato_path(c, sid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def scrivi_stato(c, sid, s):
    p = stato_path(c, sid)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f)
    os.replace(p + ".tmp", p)


def log(c, msg):
    try:
        with open(os.path.join(c["stato_dir"], "guardia.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def esce(ev, testo):
    if ev in ("UserPromptSubmit", "PostToolUse"):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": ev, "additionalContext": testo}}))
    sys.exit(0)


def ogni(s, chiave, secondi):
    """True se `chiave` non e' scattata negli ultimi `secondi` (e la segna)."""
    if time.time() - s.get(chiave, 0) < secondi:
        return False
    s[chiave] = time.time()
    return True


def senza_testo(cmd):
    """Toglie corpi di heredoc e testo fra virgolette: ; | e a capo dentro un messaggio di commit non sono comandi (G1)."""
    cmd = re.sub(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\b", " ", cmd, flags=re.S)
    via = lambda m: '""' if re.search(r"[;|&\n]", m.group(0)) else m.group(0)  # noqa: E731 (percorsi fra virgolette restano)
    cmd = re.sub(r"'[^']*'", via, cmd)
    return re.sub(r'"(?:[^"\\]|\\.)*"', via, cmd, flags=re.S)


def bash_ammesso(cmd):
    if re.search(r"--force\b|\bpush\s+-f\b", cmd):
        return False
    for pezzo in re.split(r"&&|\|\||[;|\n]", senza_testo(cmd)):
        p = pezzo.strip().lstrip("(").strip()
        while re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\S*\s+", p):  # VAR=valore comando
            p = re.sub(r"^[A-Za-z_][A-Za-z0-9_]*=\S*\s+", "", p, count=1)
        if not p or p.startswith("#"):
            continue
        w = p.split()[0].strip("'\"")
        if os.path.basename(w) in BASH_OK:
            continue
        if os.path.basename(w).startswith("python") and SCRIPT_OK.search(p):
            continue
        if SCRIPT_OK.search(w):
            continue
        return False
    return True


def strumento_ammesso(nome, inp):
    if nome in STRUMENTI_OK:
        return True
    if nome == "Skill":
        return (inp.get("skill") or "").split(":")[-1] in SKILL_OK
    if nome in ("Write", "Edit", "MultiEdit"):
        p = inp.get("file_path") or ""
        return p.endswith(".md") or p.startswith((f"{HOME}/.claude/passaggi/", f"{HOME}/.claude/consumo/"))
    if nome == "Bash":
        return bash_ammesso(inp.get("command") or "")
    return False


def tty_claude():
    """tty della sessione claude che ha lanciato l'hook (primo antenato con un tty). CG_TTY: solo prove."""
    if os.environ.get("CG_TTY"):
        return os.environ["CG_TTY"]
    p = os.getpid()
    for _ in range(12):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,tty=", "-p", str(p)], capture_output=True, text=True, timeout=3).stdout.split()
        except subprocess.SubprocessError:
            return ""
        if len(out) < 2:
            return ""
        if out[1] not in ("??", "-"):
            return "/dev/" + out[1]
        p = int(out[0])
        if p <= 1:
            return ""
    return ""


def claude_pid():
    """pid del processo claude che ha lanciato l'hook (primo antenato che e' claude). CG_PID: solo prove."""
    if os.environ.get("CG_PID"):
        return os.environ["CG_PID"]
    p = os.getppid()
    for _ in range(12):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(p)], capture_output=True, text=True, timeout=3).stdout.split(None, 1)
        except subprocess.SubprocessError:
            return ""
        if len(out) < 2:
            return ""
        if os.path.basename(out[1].split()[0]) == "claude" or "/claude " in out[1] + " ":
            return str(p)
        p = int(out[0])
        if p <= 1:
            return ""
    return ""


def lavoro_vivo(c):
    """Testo dei lavori in sottofondo vivi della sessione (vivi.py --pid), '' se nessuno; dubbio -> vivo."""
    pid = claude_pid()
    if not pid:
        return "processo claude non trovato"
    try:
        r = subprocess.run([sys.executable, c["vivi"], "--pid", pid, "--json"], capture_output=True, text=True, timeout=20)
        lista = json.loads(r.stdout or "[]") if r.returncode == 0 else None
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return f"vivi.py: {e}"
    if lista is None:
        return f"vivi.py rc={r.returncode}"
    return ", ".join(f"{x.get('kind')} {x.get('id') or x.get('pid')}" for x in lista)


def registra_riavvii(c, msg):
    try:
        with open(c["riavvii_log"], "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "GUARDIA " + msg + "\n")
    except OSError:
        pass


def firma_path(c, nome):
    return os.path.join(c["stato_dir"], f"riavvio-{nome}.json")  # per nome: la sessione nuova ha un altro id


def gia_lanciato(c, nome, sid, nota):
    """Motivo per NON rilanciare ('' = si puo'): stessa nota, stessa sessione da poco, o riavvio ancora in corso."""
    try:
        with open(firma_path(c, nome), encoding="utf-8") as f:
            g = json.load(f)
    except (OSError, ValueError):
        return ""
    if g.get("nota") == f"{os.path.getmtime(nota):.0f}":
        return "gia' lanciato per questa nota"
    if g.get("sid") == sid and time.time() - g.get("t", 0) < c["firma_s"]:
        return "gia' lanciato per questa sessione"
    pid = g.get("pid")
    if pid and time.time() - g.get("t", 0) < c["riavvio_max_s"] + 120:  # oltre: pid riusato o riavvio appeso
        try:
            os.kill(int(pid), 0)
            return f"riavvio ancora in corso (pid {pid})"
        except (OSError, ValueError):
            pass
    return ""


def motivo_nota(c, nome, nota):
    """None se la nota e' buona per il riavvio; «vecchia» se manca o non e' fresca; altrimenti il motivo dello scarto.
    23/11: una riga sopra il titolo spingeva «nome:» fuori dalla riga 2 -> nota scartata in silenzio, niente riavvio."""
    if not os.path.exists(nota) or time.time() - os.path.getmtime(nota) >= c["nota_fresca_s"]:
        return "vecchia"
    try:
        with open(nota, encoding="utf-8", errors="replace") as f:
            testa = [f.readline() for _ in range(6)]
    except OSError as e:
        return f"nota illeggibile ({e})"
    for riga in testa:
        m = re.search(r"\bnome:\s*([^\s·]+)", riga)
        if m:
            if m.group(1).upper() == nome.upper():
                return None
            return f"la nota dice «nome: {m.group(1)}», la sessione e' {nome}"
    return "nessuna riga «nome: NOME» nelle prime 6 righe della nota"


def sup(c, *argomenti):
    if not c["sup_py"]:
        return 0, ""
    env = dict(os.environ)
    if c["plancia_dati"]:
        env["PLANCIA_DATI"] = c["plancia_dati"]
    try:
        r = subprocess.run([sys.executable, c["sup_py"], *argomenti], capture_output=True, text=True, timeout=30, env=env)
    except (subprocess.SubprocessError, OSError) as e:  # G4: un sup.py appeso non deve far cadere l'hook
        return 99, f"sup.py {argomenti[0]}: {e}"
    return r.returncode, (r.stdout + r.stderr).strip()


def kind_sessione(nome):
    """kind della sessione in `claude agents --json` (per pid di claude, poi per nome); '' = non si sa. CG_KIND: solo prove."""
    if "CG_KIND" in os.environ:
        return os.environ["CG_KIND"]
    try:
        voci = json.loads(subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=5).stdout or "[]")
    except (subprocess.SubprocessError, OSError, ValueError):
        return ""
    pid = claude_pid()
    for x in voci:
        if pid and str(x.get("pid")) == pid:
            return (x.get("kind") or "").lower()
    for x in voci:
        if (x.get("name") or "").upper() == nome.upper():
            return (x.get("kind") or "").lower()
    return ""


def tty_in_scheda(tty):
    """True/False: una scheda di Terminal ha questo tty · None = non si sa (Terminal muto): si decide come prima.
    Stessa domanda di plancia/emergenza.py tty_in_scheda. CG_SCHEDA (si/no/muto): solo prove."""
    finto = os.environ.get("CG_SCHEDA")
    if finto:
        return {"si": True, "no": False}.get(finto)
    try:
        r = subprocess.run(["osascript", "-e", 'tell application "Terminal" to get tty of every tab of every window'],
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return f"/dev/{tty.removeprefix('/dev/')}" in re.findall(r"/dev/ttys\d+", r.stdout)


def senza_scheda(c, nome, tty, sid, nota):
    """12/12 (emergenza, SUP-2): coordinatore in sottofondo (claude bg) o con un tty che nessuna scheda ha -> riavvia.py
    falliva 3 volte «scheda non trovata». Ora niente riavvio, una riga in riavvii.log e firma sulla nota (una volta sola)."""
    if kind_sessione(nome) == "background":
        perche = "in sottofondo (kind background)"
    elif tty_in_scheda(tty) is False:
        perche = f"senza scheda ({tty} in nessuna scheda di Terminal)"
    else:
        return ""
    log(c, f"{nome}: {perche}, niente riavvio")
    registra_riavvii(c, f"{nome} {tty}: {perche}: niente riavvio, serve SUP-2")
    with open(firma_path(c, nome), "w", encoding="utf-8") as f:  # stessa nota = stesso rifiuto, niente riga a ogni fine turno
        json.dump({"nota": f"{os.path.getmtime(nota):.0f}", "ora": time.strftime("%Y-%m-%d %H:%M:%S"), "t": time.time(),
                   "sid": sid, "pid": None, "rifiutato": perche}, f)
    return f"Riavvio non lanciato: il coordinatore {nome} e' {perche}. Serve SUP-2 (pulsante nella Regia)."


def e_coordinatore(c, nome):
    """Un nome in `coordinatori` vale anche con «-2»: la riserva del SUP (SUP-2) e' SUPERAGENTE-2. 12/12: la config
    diceva solo SUPERAGENTE, il SUP-2 passava per agente e il riavvio delle 02:26 non e' partito (fermo fino alle 09:43)."""
    nomi = {x.upper() for x in c["coordinatori"]}
    return nome.upper() in nomi | {x + "-2" for x in nomi}


def cartella_partenza(tr, adesso):
    """Cartella in cui la sessione e' nata: la prima «cwd» della trascrizione. Quella dell'hook segue i «cd» (19/12: LOGIC
    rilanciato in una sottocartella mai approvata, fermo sulla finestra dei server MCP). Non trovata o sparita -> adesso."""
    try:
        with open(tr, encoding="utf-8", errors="ignore") as f:
            for l in f:
                if '"cwd"' not in l:
                    continue
                try:
                    p = json.loads(l).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if p:
                    return p if os.path.isdir(p) else adesso
    except OSError:
        pass
    return adesso


def lancia_riavvio(c, nome, sid, nota, cartella=None):
    """cartella None = coordinatore (--sup, trascrivi + pausa); altrimenti agente (/exit + claude -n in cartella)."""
    tty = tty_claude()
    if not tty:
        log(c, f"{nome}: tty non trovato, niente riavvio")
        return "tty della sessione non trovato: riavvio non lanciato (usa riavvia.py a mano a fine turno)"
    if cartella is None:
        rifiuto = senza_scheda(c, nome, tty, sid, nota)
        if rifiuto:
            return rifiuto
    env = dict(os.environ, **{k: str(v) for k, v in c["env_riavvio"].items()})
    if c["plancia_dati"]:
        env["PLANCIA_DATI"] = c["plancia_dati"]
    with open(os.path.join(c["stato_dir"], "riavvio.log"), "a") as lf:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--esegui-riavvio", nome, tty, sid] + ([cartella] if cartella else []),
                             stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, start_new_session=True, env=env)
    with open(firma_path(c, nome), "w", encoding="utf-8") as f:
        json.dump({"nota": f"{os.path.getmtime(nota):.0f}", "ora": time.strftime("%Y-%m-%d %H:%M:%S"), "t": time.time(),
                   "sid": sid, "pid": p.pid}, f)
    log(c, f"{nome}: riavvio lanciato su {tty}")
    registra_riavvii(c, f"{nome} {tty}: riavvio automatico lanciato dalla guardia ({'agente' if cartella else 'coordinatore'})")
    return ""


def segno_pausa(c, nome):
    return os.path.join(c["stato_dir"], f"pausa-{nome}")


def prima_riavvio(nome):
    """Lanciato da riavvia.py (--prima) a guardie verdi: messaggi nella nota, poi pausa della coda (24/11: prima partiva
    al lancio, e per tutta l'attesa la coda era in pausa con il coordinatore fermo)."""
    c = cfg()
    nota = os.path.join(c["passaggi_dir"], f"{nome}.md")
    try:
        data = os.stat(nota)
    except OSError:  # gia' letta da /riparti: niente trascrivi ne' pausa (24/11)
        log(c, f"{nome}: nota assente, niente trascrivi ne' pausa")
        sys.exit(1)
    rc, out = sup(c, "trascrivi", nota)
    log(c, f"{nome}: trascrivi rc={rc} {out[:200]}")
    if not os.path.exists(nota):
        log(c, f"{nome}: nota letta durante trascrivi, niente pausa")
        sys.exit(1)
    try:  # trascrivi riscrive la nota: senza, sembrerebbe fresca a ogni tentativo (e la firma non varrebbe piu')
        os.utime(nota, ns=(data.st_atime_ns, data.st_mtime_ns))
    except OSError:
        pass
    with open(segno_pausa(c, nome), "w") as f:  # prima della pausa: se questo processo muore a meta', si toglie lo stesso
        f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    rc, out = sup(c, "pausa", "riavvio automatico")
    log(c, f"{nome}: pausa rc={rc}")


def aggiorna_firma(c, nome, **campi):
    try:
        with open(firma_path(c, nome), encoding="utf-8") as f:
            g = json.load(f)
        g.update(campi)
        with open(firma_path(c, nome), "w", encoding="utf-8") as f:
            json.dump(g, f)
    except (OSError, ValueError):
        pass


def togli_pausa(c, nome):
    """Toglie la pausa solo se l'ha messa prima_riavvio: «riprendi» avvisa tutti gli agenti, a vuoto e' rumore."""
    try:
        os.remove(segno_pausa(c, nome))
    except OSError:
        return
    rc, _ = sup(c, "riprendi")
    log(c, f"{nome}: pausa tolta (rc={rc})")


def esegui_riavvio(nome, tty, sid, cartella=None):
    """Processo staccato: riavvia.py; sul rifiuto (uscita 2 = guardie rosse, niente scritto) RITENTA da solo fino a
    riavvio_max_s: il prossimo fine turno puo' non arrivare mai se la sessione resta ferma (24/11). Si ferma se la nota
    non c'e' piu' (letta: riavvio fatto) o non e' piu' fresca. Nota riscritta: si continua con quella. Uscita 3 = sessione
    gia' sostituita = ok. Altri fallimenti: pausa e firma tolte, riga RIAVVIO FALLITO (il guardiano avvisa)."""
    c = cfg()
    t0, n = time.time(), 0
    inizio = time.strftime("%Y-%m-%d %H:%M:%S")
    nota = os.path.join(c["passaggi_dir"], f"{nome}.md")
    arg = [cartella] if cartella else ["--sup"]
    if not cartella:
        arg += ["--prima", json.dumps([sys.executable, os.path.abspath(__file__), "--prima-riavvio", nome])]
    while True:
        n += 1
        t1 = time.time()
        aggiorna_firma(c, nome, t=t1)
        try:  # tempo massimo: alla scadenza subprocess ferma solo il suo figlio diretto (riavvia.py), mai una sessione
            r = subprocess.run([sys.executable, c["riavvia"], nome, tty, *arg, "--attendi", str(c["attendi_min"]), "--sid", sid],
                               capture_output=True, text=True, timeout=c["riavvio_max_s"])
        except subprocess.TimeoutExpired:
            r = subprocess.CompletedProcess([], 124, "", f"SCADUTO: riavvia.py oltre {c['riavvio_max_s']} s")
        esito = (r.stdout + r.stderr).strip()[-300:]
        log(c, f"{nome}: riavvia.py rc={r.returncode} in {time.time() - t1:.0f} s (tentativo {n}): {esito}")
        if r.returncode in (0, 3):
            if r.returncode == 3:
                log(c, f"{nome}: sessione gia' sostituita (uscita 3): esito buono, firma tenuta")
            try:  # riuscito: la pausa la toglie la sessione nuova, il segno non serve piu'
                os.remove(segno_pausa(c, nome))
            except OSError:
                pass
            return
        togli_pausa(c, nome)
        if r.returncode != 2:
            motivo = f"uscita {r.returncode}: {esito}"
            break
        if not os.path.exists(nota):
            motivo = ""  # letta da /riparti: riavviata in altro modo
            break
        if time.time() - t0 >= c["riavvio_max_s"]:
            motivo = f"{n} tentativi in {int((time.time() - t0) // 60)} min, ultimo: {esito}"
            break
        if time.time() - os.path.getmtime(nota) >= c["nota_fresca_s"]:
            motivo = f"nota non piu' fresca dopo {n} tentativi (riscrivila e chiudi il turno), ultimo: {esito}"
            break
        registra_riavvii(c, f"{nome} {tty}: tentativo {n} rifiutato, ritento fra {c['ritenta_s']} s")
        time.sleep(c["ritenta_s"])
    try:  # G5: firma tolta, al prossimo fine turno si riprova (riavvia.py ha la sua guardia dei 5 min)
        os.remove(firma_path(c, nome))
    except OSError:
        pass
    log(c, f"{nome}: riavvio fallito -> firma tolta ({motivo or 'nota gia letta'})")
    if motivo and r.returncode not in (9, 10) and not nome.startswith("PROVA-"):  # 9 = fatto ma doppioni; 10 = freno, ha gia' il suo allarme
        try:
            with open(c["riavvii_log"], "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f" RIAVVIO FALLITO {nome} {tty.replace('/dev/', '')} (riavvio {inizio}): "
                        + " ".join(motivo.split()) + "\n")
        except OSError:
            pass


def main():
    if os.environ.get("CONTESTO_GUARDIA") == "0":
        return
    c = cfg()
    if os.path.exists(c["off_file"]):
        return
    if len(sys.argv) > 1:
        if sys.argv[1] == "--esegui-riavvio":
            return esegui_riavvio(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] if len(sys.argv) > 5 else None)
        if sys.argv[1] == "--prima-riavvio":
            return prima_riavvio(sys.argv[2])
        if sys.argv[1] == "--misura":
            t0 = time.perf_counter()
            n, k = misura(sys.argv[2])
            print(f"{n or '?'} {k}K ({(time.perf_counter() - t0) * 1000:.1f} ms)")
            return
    try:
        d = json.load(sys.stdin)
    except ValueError:
        return
    if d.get("agent_id"):  # chiamata di un sotto-agente: transcript_path e' della MADRE, il suo contesto non lo riguarda (18/12)
        return
    ev, sid, tr = d.get("hook_event_name", ""), d.get("session_id", ""), d.get("transcript_path", "")
    if not sid or not tr:
        return
    s = leggi_stato(c, sid)
    nome, k = misura(tr, s.get("nome", ""))
    if not nome:
        return
    s["nome"], s["k"] = nome, k
    coord = e_coordinatore(c, nome)
    try:
        if coord:
            coordinatore(c, d, ev, s, nome, k, sid)
        else:
            agente(c, d, ev, s, nome, k, sid)
    finally:
        scrivi_stato(c, sid, s)


def agente(c, d, ev, s, nome, k, sid):
    a, b = c["soglie_agente"]
    nota = os.path.join(c["passaggi_dir"], f"{nome}.md")
    if ev == "PreToolUse":
        if k >= b and not strumento_ammesso(d.get("tool_name", ""), d.get("tool_input") or {}):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                  "permissionDecisionReason": f"BLOCCO CONTESTO {k}K (>= {b}K): niente lavoro nuovo. Ammessi solo: "
                  "/passaggio (Skill), lettura, scrittura di .md, git, passaggi.py, TaskStop, SendMessage. "
                  "Scrivi la nota e chiudi il turno: il riavvio parte da solo."}}))
            log(c, f"{nome}: negato {d.get('tool_name')} a {k}K")
        return
    if ev == "Stop":
        perche_no = motivo_nota(c, nome, nota)
        if perche_no not in (None, "vecchia"):
            firma = os.path.getmtime(nota)
            if s.get("t_nota_scartata") != firma:  # una volta per versione della nota, non a ogni fine turno
                s["t_nota_scartata"] = firma
                log(c, f"{nome}: nota fresca scartata: {perche_no}")
                registra_riavvii(c, f"{nome}: riavvio automatico NON lanciato, nota fresca scartata: {perche_no}")
                print(json.dumps({"systemMessage": f"Riavvio non lanciato: {perche_no}. Correggi l'intestazione della "
                                  "nota (riga 1 titolo, riga 2 «nome: NOME · …») e chiudi il turno."}))
                return  # una sola risposta per fine turno (sotto ci sarebbe il «block» dei 200K)
        if perche_no is None:
            perche = gia_lanciato(c, nome, sid, nota)
            if perche:
                return
            vivo = lavoro_vivo(c)
            if vivo:
                if ogni(s, "t_vivo", 600):
                    log(c, f"{nome}: nota pronta ma lavoro vivo ({vivo[:200]}): niente riavvio")
                    registra_riavvii(c, f"{nome}: riavvio automatico rimandato, lavoro in sottofondo vivo: {vivo[:200]}")
                    print(json.dumps({"systemMessage": f"Riavvio rimandato: lavoro in sottofondo vivo ({vivo[:200]}). "
                                      "Fermalo (TaskStop) o aspetta che finisca, poi chiudi il turno."}))
                return
            errore = lancia_riavvio(c, nome, sid, nota,
                                    cartella_partenza(d["transcript_path"], d.get("cwd") or os.getcwd()))
            if errore:
                print(json.dumps({"systemMessage": errore}))
            return
        if d.get("stop_hook_active"):
            return
        if k >= b and ogni(s, "t_stop", 600):
            print(json.dumps({"decision": "block", "reason":
                  f"CONTESTO {k}K: BLOCCO. Lascia finire i lavori vivi, poi /passaggio e chiudi il turno: "
                  "il riavvio lo lancia l'hook (NON riavvia.py, NON chiederlo al coordinatore)."}))
        return
    if ev not in ("UserPromptSubmit", "PostToolUse"):
        return
    if k >= b and (ev == "UserPromptSubmit" or ogni(s, "t_soll", 600)):
        esce(ev, f"CONTESTO {k}K (>= {b}K): /passaggio al primo punto sicuro (fine del passo, niente build o test a meta'), "
                 "poi fine turno: il riavvio parte da solo (gli strumenti di lavoro sono negati).")
    if a <= k < b and ogni(s, "t_avv", 1800):
        esce(ev, f"CONTESTO {k}K (>= {a}K): finito il lavoro in corso, /passaggio prima di cominciarne un altro.")


def coordinatore(c, d, ev, s, nome, k, sid):
    a, b, z = c["soglie_coordinatore"]
    nota = os.path.join(c["passaggi_dir"], f"{nome}.md")
    if ev == "PreToolUse":
        if k >= z and not strumento_ammesso(d.get("tool_name", ""), d.get("tool_input") or {}):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                  "permissionDecisionReason": f"BLOCCO CONTESTO {k}K (>= {z}K): niente lavoro nuovo. Ammessi solo: "
                  "/passaggio (Skill), lettura, scrittura di .md e file in ~/.claude, git, passaggi.py/sup.py, "
                  "TaskStop/CronDelete, SendMessage. Scrivi la nota e chiudi il turno: il riavvio parte da solo."}}))
            log(c, f"{nome}: negato {d.get('tool_name')} a {k}K")
        return
    if ev == "Stop":
        fresca = os.path.exists(nota) and time.time() - os.path.getmtime(nota) < c["nota_fresca_s"]
        if fresca:
            if gia_lanciato(c, nome, sid, nota):
                return
            errore = lancia_riavvio(c, nome, sid, nota)
            if errore:
                print(json.dumps({"systemMessage": errore}))
            return
        if d.get("stop_hook_active"):
            return
        if k >= z or (k >= b and ogni(s, "t_stop", 600)):
            print(json.dumps({"decision": "block", "reason":
                  f"CONTESTO {k}K: {'BLOCCO' if k >= z else 'sollecito'}. Se hai lavori vivi (sotto-agenti, build) lasciali "
                  "finire; altrimenti adesso: avvisa gli agenti che lavorano, ferma i tuoi Monitor e cron, /passaggio, "
                  "poi chiudi il turno. Il riavvio lo lancia l'hook a fine turno: NON lanciare riavvia.py."}))
        return
    if ev not in ("UserPromptSubmit", "PostToolUse"):
        return
    if k >= z:
        esce(ev, f"BLOCCO CONTESTO {k}K (>= {z}K): solo /passaggio. Gli strumenti di lavoro sono negati. "
                 "Nota scritta + fine turno = riavvio automatico.")
    if k >= b and (ev == "UserPromptSubmit" or ogni(s, "t_soll", 300)):
        esce(ev, f"SOLLECITO CONTESTO {k}K (>= {b}K): riavviati il prima possibile. Nessun lavoro nuovo; chiudi quello vivo, "
                 "poi /passaggio e fine turno (il riavvio lo lancia l'hook, non tu). I messaggi che arrivano: nella nota, non si lavorano.")
    if a <= k < b and ((ev == "UserPromptSubmit" and ogni(s, "t_avv", 1800)) or not s.get("avvisato")):
        s["avvisato"] = True
        s["t_avv"] = time.time()
        esce(ev, f"AVVISO CONTESTO {k}K (>= {a}K): prepara il riavvio. Finisci i lavori in corso, non andare in pausa; "
                 "appena fermo: /passaggio e fine turno (il riavvio parte da solo). I messaggi nuovi si scrivono nella nota senza lavorarli.")


if __name__ == "__main__":
    main()
