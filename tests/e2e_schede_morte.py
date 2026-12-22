#!/usr/bin/env python3
"""Real test (opens Terminal windows, no tokens): a dead tab «[Process completed]» and a live tab on the SAME tty.

Bug 22/12 (SUP): riavvia.py read the dead tabs left by an old test whose tty had been reused by a live agent, and
exited with 8 («casella non svuotata»). Fix: AppleScript lookups by tty skip tabs with no process (busy = false also hits idle live shells, 22/12 21:37).

Steps: open window A (writes its tty, prints MORTA, exits → dead tab, if the Terminal profile keeps it open);
open window B (writes its tty, prints VIVA, sleeps). If B got A's tty, both tabs share it: riavvia.leggi_schermo
must return B's screen (VIVA), and the old lookup (without busy) returns A's (MORTA), proving the case is real.
If the tty is not reused the test says so and exits 2 (not proven). Both windows are closed at the end.

Use: python3 tests/e2e_schede_morte.py
"""
import importlib.util, os, subprocess, sys, tempfile, time

QUI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("riavvia", os.path.join(QUI, "..", "tools", "riavvia.py"))
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)

D = tempfile.mkdtemp(prefix="schede-morte-")


def command(nome, corpo):
    p = os.path.join(D, nome + ".command")
    with open(p, "w") as f:
        f.write("#!/bin/zsh\n" + corpo + "\n")
    os.chmod(p, 0o755)
    subprocess.run(["/usr/bin/open", "-a", "Terminal", p], check=True)


def aspetta_file(p, s=20):
    for _ in range(s * 4):
        if os.path.exists(p) and open(p).read().strip():
            return open(p).read().strip()
        time.sleep(0.25)
    return None


def osa(*righe, args=()):
    return subprocess.run(["osascript", *[x for r in righe for x in ("-e", r)], *args],
                          capture_output=True, text=True, timeout=15).stdout


def leggi_vecchio(tty):
    vecchio = [r.replace(" and (count of processes of t) > 0", "") for r in rv.LEGGI_SCHEDA]
    return osa(*vecchio, args=(tty,)).splitlines()


def conta(tty):
    """(tabs with this tty, of which busy) — the dead/live pair is real only if 2, 1."""
    r = osa('on run argv', 'tell application "Terminal"', 'set n to 0', 'set v to 0', 'repeat with w in windows',
            'repeat with t in tabs of w', 'if tty of t is (item 1 of argv) then', 'set n to n + 1',
            'if busy of t then set v to v + 1', 'end if', 'end repeat', 'end repeat', 'end tell',
            'return (n as text) & " " & (v as text)', 'end run', args=(tty,)).split()
    return tuple(int(x) for x in r) if len(r) == 2 else None


def chiudi(tty):
    osa('on run argv', 'tell application "Terminal"', 'repeat with w in (windows as list)',
        'if (count of tabs of w) is 1 and tty of tab 1 of w is (item 1 of argv) and not busy of tab 1 of w then close w saving no',
        'end repeat', 'end tell', 'end run', args=(tty,))


def main():
    assert all("count of processes of t" in " ".join(x) for x in (rv.APPLESCRIPT, rv.LEGGI_SCHEDA)), "fix missing"
    fa, fb = os.path.join(D, "a"), os.path.join(D, "b")
    command("a", f"tty > {fa}; echo MORTA-SCHEDA; exit 0")
    ta = aspetta_file(fa)
    time.sleep(2)
    command("b", f"tty > {fb}; echo VIVA-SCHEDA; sleep 90")
    tb = aspetta_file(fb)
    time.sleep(2)
    esito = 1
    try:
        print(f"A {ta}  B {tb}")
        if not ta or ta != tb:
            print("tty non riusato: caso non provato")
            esito = 2
        else:
            c = conta(tb)
            print("schede su quel tty (tutte, vive):", c)
            if c != (2, 1):
                print("non ci sono una morta e una viva sullo stesso tty: caso non provato")
                return 2
            nuovo, vecchio = "\n".join(rv.leggi_schermo(tb)), "\n".join(leggi_vecchio(tb))
            print("nuovo legge:", "VIVA" if "VIVA-SCHEDA" in nuovo else "MORTA" if "MORTA-SCHEDA" in nuovo else "?")
            print("vecchio legge (dipende dall'ordine delle finestre):", "VIVA" if "VIVA-SCHEDA" in vecchio else "MORTA" if "MORTA-SCHEDA" in vecchio else "?")
            esito = 0 if "VIVA-SCHEDA" in nuovo and "MORTA-SCHEDA" not in nuovo else 1
    finally:
        if tb:  # only B's own tty: its shell and sleep are ours. Windows are closed only when dead (not busy).
            subprocess.run(["pkill", "-t", tb.replace("/dev/", "")], capture_output=True)
            time.sleep(1.5)
        for t in {ta, tb} - {None}:
            chiudi(t)
            chiudi(t)
    print("VERDE" if esito == 0 else "ROSSO" if esito == 1 else "NON PROVATO")
    return esito


if __name__ == "__main__":
    sys.exit(main())
