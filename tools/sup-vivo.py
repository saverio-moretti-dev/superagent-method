#!/usr/bin/env python3
"""sup-vivo: keeps the coordinator session (SUPERAGENTE) alive.

Run once per launchd tick (StartInterval 60). Each run reads the world, asks the pure function `decidi(stato)`
what to do, and does at most one thing:
  nulla   - the coordinator (or its -2 stand-in) is alive
  aspetta - absent, but a restart / handoff / stand-in / network outage is in progress, or we are unsure
  riapri  - absent for N ticks in a row: open a NEW Terminal window running
            `claude -n NAME --remote-control NAME "/riparti name"` from a .command file (open -a Terminal:
            LaunchServices, no Apple Events, so no permission dialog)
  freno   - too many reopenings in the window: do nothing, log FRENO, leave an alarm file

It never renames, closes or kills anything (two-coordinator cases stay with nomi_sup.py and the coordinator).
Off switch: create the file given by --spento (default ~/.claude/passaggi/SUP-VIVO.spento), or
`launchctl bootout gui/$(id -u)/com.sembrana.sup-vivo`.

Every path and the name are arguments, so tests run on a fake session (PROVA-SUPVIVO) and never on the live one.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request

CASA = os.path.expanduser("~")

# --- the pure decision -------------------------------------------------------------------------------------

ASSENZE_N = 3          # ticks absent in a row before reopening (~3 min)
VERIFICA_S = 180       # after a reopening, wait this long for the session to show up
FRENO_N = 2            # at most this many reopenings ...
FRENO_S = 60 * 60      # ... in this window


def decidi(s):
    """s: dict with
         vivo (True/False/None=unknown), riavvio (str|None), blocco (str|None), sup2 (str|None),
         passaggio (str|None), rete (bool), spento (bool), assenze (int, before this tick),
         riaperture (list of epoch s), riaperto_t (epoch s of last reopening not yet verified, or None),
         adesso (epoch s)
       returns (azione, motivo, assenze_dopo)."""
    if s.get("spento"):
        return "aspetta", "spento (file di spegnimento)", 0
    if s.get("vivo") is True:
        return "nulla", "vivo", 0
    if s.get("vivo") is None:
        return "aspetta", "claude agents non risponde: non si decide", s.get("assenze", 0)
    adesso = s["adesso"]
    if s.get("riaperto_t") and adesso - s["riaperto_t"] < VERIFICA_S:
        return "aspetta", f"riaperto {int(adesso - s['riaperto_t'])} s fa, in verifica", 0
    for chiave in ("riavvio", "blocco", "sup2", "passaggio"):
        if s.get(chiave):
            return "aspetta", s[chiave], 0
    if not s.get("rete"):
        return "aspetta", "rete assente", s.get("assenze", 0)
    assenze = s.get("assenze", 0) + 1
    if assenze < ASSENZE_N:
        return "aspetta", f"assente {assenze}/{ASSENZE_N}", assenze
    recenti = [t for t in s.get("riaperture", []) if adesso - t < FRENO_S]
    if len(recenti) >= FRENO_N:
        return "freno", f"{len(recenti)} riaperture in {FRENO_S // 60} min", assenze
    return "riapri", f"assente da {assenze} giri", 0


# --- reading the world -------------------------------------------------------------------------------------

def ora():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def nomi_di(nome):
    return {nome, nome + "-2"}


def agenti(claude):
    """Names of interactive sessions with a pid, or None if `claude agents` does not answer."""
    try:
        r = subprocess.run([claude, "agents", "--json"], capture_output=True, text=True, timeout=30)
        dati = json.loads(r.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    return {a.get("name") for a in dati if a.get("pid") and a.get("kind", "interactive") == "interactive"}


def e_riavvio(cmd):
    """Same rule as riavvia.py: the process IS riavvia.py/.sh, not a shell that names it."""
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


def g_riavvio(nome, ps_testo=None):
    if ps_testo is None:
        try:
            ps_testo = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True,
                                      timeout=10).stdout
        except subprocess.SubprocessError:
            return "ps non risponde"
    for riga in ps_testo.splitlines():
        pid, _, cmd = riga.strip().partition(" ")
        if pid.isdigit() and e_riavvio(cmd) and (nome in cmd.split() or "--sup" in cmd.split()):
            return f"riavvio in corso: pid {pid}"
    return None


def g_blocco(nome, cartella, max_s=300, adesso=None):
    adesso = adesso or time.time()
    try:
        voci = os.listdir(cartella)
    except OSError:
        return None
    for v in voci:
        if not v.endswith(".json"):
            continue
        try:
            with open(os.path.join(cartella, v), encoding="utf-8") as f:
                b = json.load(f)
        except (OSError, ValueError):
            continue
        if b.get("nome") in nomi_di(nome) and adesso - b.get("t", 0) < max_s:
            return f"blocco di riavvio fresco {v} ({int(adesso - b.get('t', 0))} s)"
    return None


def eta(p, adesso=None):
    try:
        return (adesso or time.time()) - os.path.getmtime(p)
    except OSError:
        return None


def g_sup2(p, max_s=30 * 60, adesso=None):
    e = eta(p, adesso)
    return f"SUP-2 in corso ({int(e)} s)" if e is not None and e < max_s else None


def g_passaggio(nome, cartella, max_s=15 * 60, pronto_s=15 * 60, adesso=None):
    e = eta(os.path.join(cartella, nome + ".md"), adesso)
    if e is not None and e < max_s:
        return f"passaggio in corso: nota scritta {int(e)} s fa"
    e = eta(os.path.join(cartella, nome + ".pronto"), adesso)
    if e is not None and e < pronto_s:
        return f"passaggio in corso: .pronto di {int(e)} s fa"
    return None


def rete_ok(url, forza_ko=None):
    if forza_ko and os.path.exists(forza_ko):
        return False
    try:
        urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=8).close()
        return True
    except urllib.error.HTTPError as e:
        e.close()
        return True   # the server answered: network is there
    except (urllib.error.URLError, OSError, ValueError):
        return False


# --- acting ------------------------------------------------------------------------------------------------

def scrivi_command(p, cartella, nome, claude):
    """A .command file: Terminal opens it in a new window. Interactive login zsh so the user's `claude` wrapper and
    PATH are the usual ones."""
    dentro = (f"cd {shlex.quote(cartella)} && CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false "
              f"{claude} -n {shlex.quote(nome)} --remote-control {shlex.quote(nome)} "
              f"{shlex.quote('/riparti ' + nome.lower())}")
    with open(p, "w", encoding="utf-8") as f:
        f.write("#!/bin/zsh\n# scritto da sup-vivo.py " + ora() + "\nexec /bin/zsh -lic " + shlex.quote(dentro) + "\n")
    os.chmod(p, 0o755)
    return dentro


def apri(p):
    r = subprocess.run(["/usr/bin/open", "-a", "Terminal", p], capture_output=True, text=True, timeout=30)
    return r.returncode, (r.stderr or r.stdout).strip()


# --- one tick ----------------------------------------------------------------------------------------------

def carica(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def salva(p, d):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, p)


def registra(log, msg):
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{ora()} {msg}\n")


def leggi_stato(a, mem, adesso):
    nomi = agenti(a.claude)
    return {
        "vivo": None if nomi is None else bool(nomi & nomi_di(a.nome)),
        "riavvio": g_riavvio(a.nome),
        "blocco": g_blocco(a.nome, a.blocchi, adesso=adesso),
        "sup2": g_sup2(a.sup2, adesso=adesso),
        "passaggio": g_passaggio(a.nome, a.passaggi, adesso=adesso),
        "rete": rete_ok(a.url, a.rete_ko),
        "spento": os.path.exists(a.spento),
        "assenze": mem.get("assenze", 0),
        "riaperture": mem.get("riaperture", []),
        "riaperto_t": mem.get("riaperto_t"),
        "adesso": adesso,
    }


def giro(a):
    os.makedirs(a.stato_dir, exist_ok=True)
    memf = os.path.join(a.stato_dir, "stato.json")
    mem = carica(memf)
    adesso = time.time()
    s = leggi_stato(a, mem, adesso)

    # verification of the last reopening
    if mem.get("riaperto_t"):
        if s["vivo"] is True:
            registra(a.log, f"RIAPERTO verificato: {a.nome} presente dopo {int(adesso - mem['riaperto_t'])} s")
            mem["riaperto_t"] = None
        elif adesso - mem["riaperto_t"] >= VERIFICA_S:
            registra(a.log, f"FALLITO: {a.nome} non comparso entro {VERIFICA_S} s dalla riapertura")
            mem["riaperto_t"] = None
            s["riaperto_t"] = None

    azione, motivo, mem["assenze"] = decidi(s)
    tipo = azione + ":" + re.sub(r"[\d(),:.]+", "", motivo).split(" ")[0]   # log only when the kind of reason changes
    if tipo != mem.get("ultima") or azione in ("riapri", "freno") or "assente" in motivo:
        registra(a.log, f"{azione.upper()} {a.nome}: {motivo}")
    mem["ultima"] = tipo

    if azione == "freno":
        with open(a.allarme, "w", encoding="utf-8") as f:
            f.write(f"{ora()} sup-vivo: freno, {motivo}. {a.nome} assente e non riaperto.\n")
    elif azione == "riapri":
        # recheck everything right before acting (like riavvia.py)
        s2 = leggi_stato(a, mem, time.time())
        s2["assenze"] = ASSENZE_N  # absence already proved
        az2, mot2, _ = decidi(s2)
        if az2 != "riapri":
            registra(a.log, f"RIAPERTURA ANNULLATA al ricontrollo: {mot2}")
            mem["assenze"] = 0
        else:
            cmdf = os.path.join(a.stato_dir, "apri-" + a.nome + ".command")
            dentro = scrivi_command(cmdf, a.cartella, a.nome, a.claude_shell)
            if a.secco:
                registra(a.log, f"A SECCO, non aperto: {dentro}")
            else:
                rc, err = apri(cmdf)
                registra(a.log, f"APERTO {cmdf} (open rc {rc}{': ' + err if err else ''})")
            mem["riaperture"] = [t for t in mem.get("riaperture", []) if time.time() - t < FRENO_S] + [time.time()]
            mem["riaperto_t"] = time.time()
    salva(memf, mem)
    return azione, motivo


def argomenti(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--nome", default="SUPERAGENTE")
    p.add_argument("--cartella", required=True, help="cartella dove riaprire la sessione")
    p.add_argument("--claude", default=os.path.join(CASA, ".local", "bin", "claude"), help="binario per claude agents")
    p.add_argument("--claude-shell", default="claude", help="comando usato nel .command (default: la funzione utente)")
    p.add_argument("--passaggi", default=os.path.join(CASA, ".claude", "passaggi"))
    p.add_argument("--blocchi", default=os.path.join(CASA, ".claude", "consumo", "riavvii"))
    p.add_argument("--sup2", required=True, help="file sup2.json della Regia")
    p.add_argument("--spento", default=None)
    p.add_argument("--allarme", default=None)
    p.add_argument("--stato-dir", default=os.path.join(CASA, ".claude", "consumo", "sup-vivo"))
    p.add_argument("--log", default=os.path.join(CASA, "Library", "Logs", "SEM Brana", "sup-vivo.log"))
    p.add_argument("--url", default="https://api.anthropic.com")
    p.add_argument("--rete-ko", default=None, help="se questo file esiste la rete si considera assente (prove)")
    p.add_argument("--secco", action="store_true", help="decide e scrive il .command ma non apre niente")
    a = p.parse_args(argv)
    a.spento = a.spento or os.path.join(a.passaggi, "SUP-VIVO.spento")
    a.allarme = a.allarme or os.path.join(a.passaggi, "SUP-VIVO.freno")
    return a


if __name__ == "__main__":
    az, mot = giro(argomenti())
    print(az, mot)
