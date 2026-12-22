#!/usr/bin/env python3
"""Test di tools/riavvia.py — nessun invio vero: HOME temporanea, `claude agents`, ps e osascript finti, orologio finto.

Lancio:  python3 -m unittest discover -s tests -v     (dalla radice di superagent-method)

Casi (ordine SUP 11/11 17:58): idle · busy vero (turno aperto, tool in corso, permesso) · busy con turno finito e
comando in sottofondo (caso misurato 11/11 17:46) · local_command dopo /clear · trascrizione vuota/assente dopo /clear ·
cron che sveglia a metà attesa · messaggio Regia in arrivo · quiete < 20 s · nota scaduta al lancio · nota scritta
durante l'attesa · nota già .letta (SUPERATO) · doppia attesa sulla stessa scheda · blocco 5 min · sequenza completa
--sup · log ATTESA senza doppioni · integrazione sulle trascrizioni vere (se presenti sul Mac).
"""
import glob, importlib.util, json, os, shutil, subprocess, sys, tempfile, time, types, unittest
from unittest import mock

QUI = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("RIAVVIA_SCRIPT") or os.path.join(QUI, "..", "tools", "riavvia.py")  # RIAVVIA_SCRIPT: prova una copia
CASA_VERA = os.path.expanduser("~")
TTY = "/dev/ttys002"
SID = "11111111-2222-3333-4444-555555555555"


def carica(home):
    with mock.patch.dict(os.environ, {"HOME": home}):
        spec = importlib.util.spec_from_file_location("riavvia_test", SCRIPT)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    return m


# voci tipiche delle trascrizioni (forme copiate da trascrizioni vere dell'11/11)
FINE = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "fatto"}]}},
        {"type": "system", "subtype": "stop_hook_summary"}, {"type": "system", "subtype": "turn_duration"},
        {"type": "bridge-session"}, {"type": "cost-state"}]
CLEAR = [{"type": "custom-title"}, {"type": "agent-name"}, {"type": "mode"}, {"type": "session-owner"},
         {"type": "bridge-session"}, {"type": "file-history-snapshot"}, {"type": "attachment"},
         {"type": "user", "message": {"content": "<local-command-caveat>The command below was run directly…</local-command-caveat>"}},
         {"type": "user", "message": {"content": "<command-name>/clear</command-name> <command-message>clear</command-message>"}},
         {"type": "system", "subtype": "local_command"}, {"type": "file-history-snapshot"}]
TOOL_APERTO = [{"type": "user", "message": {"content": "fai x"}},
               {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]}}]
TOOL_RISULTATO = TOOL_APERTO + [{"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}]
CRON = FINE + [{"type": "queue-operation"}, {"type": "system", "subtype": "scheduled_task_fire"},
               {"type": "user", "message": {"content": "Giro Regia (SUP)…"}}, {"type": "attachment"}, {"type": "api-request"}]
REGIA_IN_ARRIVO = FINE + [{"type": "queue-operation"}]


class Orologio:
    """time finto: sleep avanza il tempo e chiama un gancio (per cambiare lo stato a metà attesa)."""

    def __init__(self, t):
        self.t, self.gancio, self.dormito = t, None, 0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.dormito += s
        if self.gancio:
            self.gancio(self)

    def strftime(self, f, *a):
        return time.strftime(f, time.localtime(self.t))


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="riavvia-test-")
        self.r = carica(self.home)
        self.ora = Orologio(time.time())
        self.r.time = self.ora
        os.makedirs(os.path.join(self.home, ".claude", "passaggi"))
        os.makedirs(os.path.join(self.home, ".claude", "projects", "p"))
        self.stato = "busy"
        self.sid = SID
        self.inviati = []
        self.r.sessione = lambda nome: [{"name": nome, "pid": 4242, "status": self.stato, "sessionId": self.sid}]
        self.r.tty_di = lambda pid: "ttys002"
        self.r.g_altri = lambda tty: None
        self.scrivi_vero = self.r.scrivi  # per Muto: osascript finto che non risponde

        def scrivi(tty, testo, prova, svuota=0):  # sessione finta: /clear e /riparti partono davvero
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            self.simula(testo)
            return True
        self.r.scrivi = scrivi
        self.r.pulisci = lambda tty, prova: True  # la casella sullo schermo non c'è nei test: vedi Casella

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    # aiuti
    def simula(self, testo):
        """Effetto vero di un comando ben scritto: /clear = sessionId e trascrizione nuovi; /riparti = voce comando."""
        if testo == "/clear":
            self.sid = "aaaaaaaa-bbbb-cccc-dddd-%012d" % len(self.inviati)
            self.trascrivi(CLEAR, fa_s=0)
        elif testo.startswith("/riparti"):
            p = self.trascrivi_aggiungi([{"type": "user", "message": {"content": "<command-name>/riparti</command-name>"}},
                                         {"type": "system", "subtype": "turn_duration"}])

    def trascrivi_aggiungi(self, voci):
        p = os.path.join(self.home, ".claude", "projects", "p", f"{self.sid}.jsonl")
        quando = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.ora.t))  # come le trascrizioni vere
        with open(p, "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(dict(v, timestamp=quando)) + "\n" for v in voci))
        os.utime(p, (self.ora.t - 60, self.ora.t - 60))
        return p

    def trascrivi(self, voci, fa_s=60, sid=None):
        p = os.path.join(self.home, ".claude", "projects", "p", f"{sid or self.sid}.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(v) + "\n" for v in voci))
        os.utime(p, (self.ora.t - fa_s, self.ora.t - fa_s))
        return p

    def nota(self, fa_s=60, nome="SUPERAGENTE", letta=False):
        p = os.path.join(self.home, ".claude", "passaggi", f"{nome}{'.letta' if letta else ''}.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"# PASSAGGIO\nnome: {nome}\n")
        os.utime(p, (self.ora.t - fa_s, self.ora.t - fa_s))
        return p

    def log(self):
        try:
            with open(self.r.LOG, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    con_ferma = False  # i casi fino al 13/11 provano il resto: il passo h (B4) ha la sua classe Ferma

    def lancia(self, *argv):
        argv = list(argv) + ([] if self.con_ferma else ["--senza-ferma"])
        with self.assertRaises(SystemExit) as e, mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.r.main(argv)
        return e.exception.code


class Regola(Base):
    """stato_voci / g_ferma: la regola unica."""

    def test_01_idle(self):
        self.stato = "idle"
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY))

    def test_02_busy_vero_tool_aperto(self):
        self.trascrivi(TOOL_APERTO, fa_s=120)  # anche fermo da 2 min (permesso in attesa) resta al lavoro
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_03_busy_vero_tool_risultato(self):
        self.trascrivi(TOOL_RISULTATO, fa_s=60)
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_04_busy_ma_turno_finito_sottofondo(self):
        self.trascrivi(FINE, fa_s=60)  # caso 11/11 17:46: busy per un comando in sottofondo
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY))

    def test_05_local_command_dopo_clear(self):
        self.trascrivi(CLEAR, fa_s=30)
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY, dopo_clear=True))
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY))  # stessa regola anche fuori dal punto del /clear

    def test_06_vuota_o_assente_dopo_clear(self):
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY, dopo_clear=True))  # file non ancora creato
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))    # fuori dal /clear: non dimostrabile
        self.trascrivi([{"type": "bridge-session"}, {"type": "mode"}], fa_s=30)
        self.assertIsNone(self.r.g_ferma("SUPERAGENTE", TTY, dopo_clear=True))
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_07_cron_a_meta(self):
        self.trascrivi(CRON, fa_s=30)
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_08_messaggio_regia_in_arrivo(self):
        self.trascrivi(REGIA_IN_ARRIVO, fa_s=30)
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_09_quiete_sotto_20s(self):
        self.trascrivi(FINE, fa_s=5)
        self.assertIn("scritta 5 s fa", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_10_tipo_sconosciuto_conta_come_lavoro(self):
        self.trascrivi(FINE + [{"type": "nuovo-tipo-mai-visto"}], fa_s=60)
        self.assertIn("sta lavorando", self.r.g_ferma("SUPERAGENTE", TTY))

    def test_11_altra_scheda(self):
        self.r.tty_di = lambda pid: "ttys009"
        self.stato = "idle"
        self.assertIn("nessuna sessione SUPERAGENTE su ttys002", self.r.g_ferma("SUPERAGENTE", TTY))


class Attesa(Base):
    """main(): nota, SUPERATO, doppia attesa, blocco, sequenza --sup, log."""

    def test_12_nota_scaduta_al_lancio(self):
        self.stato = "idle"
        self.nota(fa_s=11 * 60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 2)
        self.assertEqual(self.inviati, [])
        self.assertIn("min prima del lancio", self.log())

    def test_13_nota_non_scade_durante_attesa(self):
        self.nota(fa_s=8 * 60)  # scritta 8 min prima del lancio; il SUP lavora ancora 5 min
        self.trascrivi(TOOL_APERTO, fa_s=60)
        lancio = self.ora.t

        def gancio(o):
            if o.t - lancio >= 300 and self.stato != "idle":
                self.stato = "idle"
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 0)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/riparti superagente"])
        self.assertGreaterEqual(self.inviati[0][2] - lancio, 300)

    def test_14_nota_scritta_durante_attesa(self):
        self.stato = "idle"
        lancio = self.ora.t
        self.trascrivi(FINE)

        def gancio(o):
            if o.t - lancio >= 120 and not os.path.exists(os.path.join(self.home, ".claude", "passaggi", "SUPERAGENTE.md")):
                self.nota(fa_s=0)
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "5"), 0)
        self.assertEqual(len(self.inviati), 2)

    def test_15_nota_gia_letta_superato(self):
        self.nota(fa_s=60)
        self.trascrivi(TOOL_APERTO)
        lancio = self.ora.t

        def gancio(o):  # a metà attesa un /riparti fatto da altri legge la nota
            n = os.path.join(self.home, ".claude", "passaggi", "SUPERAGENTE.md")
            if o.t - lancio >= 60 and os.path.exists(n):
                os.remove(n)
                self.nota(fa_s=0, letta=True)
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 3)
        self.assertEqual(self.inviati, [])
        self.assertIn("SUPERATO", self.log())

    def test_16_altra_sessione_sul_tty_superato(self):
        self.nota(fa_s=60)
        self.trascrivi(TOOL_APERTO)
        self.r.avvio_pid = lambda pid: self.ora.t - 3600  # processo partito prima: sessione estranea

        def gancio(o):
            self.sid = "99999999-0000-0000-0000-000000000000"
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 3)
        self.assertEqual(self.inviati, [])
        self.assertIn("altra sessione SUPERAGENTE", self.log())
        self.assertNotIn("già fatto", self.log())

    def _sessione_cambia(self, effetto):
        """15/11: un altro riavvia.py (o la sessione stessa) riavvia durante l'attesa → sessionId nuovo."""
        self.nota(fa_s=60)
        self.trascrivi(TOOL_APERTO)
        self.r.avvio_pid = lambda pid: self.ora.t - 3600
        lancio = self.ora.t

        def gancio(o):
            if o.t - lancio >= 30 and self.sid == SID:
                self.sid = "e23f57dd-0000-0000-0000-000000000000"
                effetto()
        self.ora.gancio = gancio
        return self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15")

    def test_16b_riavviato_da_altro_riavvia_gia_fatto(self):
        rc = self._sessione_cambia(lambda: self.r.registra(f"RIAVVIATO SUPERAGENTE {self.r.tty_corto(TTY)}: verificato (prova)"))
        self.assertEqual(rc, 3)
        self.assertEqual(self.inviati, [])
        self.assertIn("SUPERATO SUPERAGENTE ttys002: riavvio già fatto da un altro riavvio", self.log())
        self.assertNotIn("altra sessione", self.log())

    def test_16c_riavviato_vecchio_nel_log_non_conta(self):
        self.r.registra(f"RIAVVIATO SUPERAGENTE {self.r.tty_corto(TTY)}: verificato (ieri)")  # prima della partenza
        self.ora.t += 5
        self.assertEqual(self._sessione_cambia(lambda: None), 3)
        self.assertIn("altra sessione", self.log())

    def test_16d_processo_nuovo_gia_fatto(self):
        def nuovo():
            self.r.avvio_pid = lambda pid: self.ora.t - 1
        self.assertEqual(self._sessione_cambia(nuovo), 3)
        self.assertIn("riavvio già fatto: sessione SUPERAGENTE ripartita", self.log())

    def test_16e_nota_letta_ma_nuova_nota_gia_fatto(self):
        def letta():
            self.nota(fa_s=0, letta=True)  # /riparti ha letto; la NOME.md vecchia resta (riscritta subito dopo)
        self.assertEqual(self._sessione_cambia(letta), 3)
        self.assertIn("riavvio già fatto", self.log())

    # 15/11 SPLICE (Dottore, lavoro 4): riavvio fatto dalla guardia POCO PRIMA del lancio → uscita 3 subito
    def _riavviato_fa(self, fa_s, verso=None):
        self.ora.t -= fa_s
        self.r.registra(f"RIAVVIATO PROVA-A {self.r.tty_corto(TTY)}: verificato (sessione 0aaaaaaa → {(verso or SID)[:8]}, /riparti partito)")
        self.ora.t += fa_s
        self.stato = "idle"
        self.trascrivi(FINE)
        self.nota(fa_s=200, nome="PROVA-A", letta=True)

    def test_16f_riavviato_prima_del_lancio_esce_subito(self):
        self._riavviato_fa(170)
        lancio = self.ora.t
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--attendi", "3"), 3)
        self.assertEqual(self.inviati, [])
        self.assertLess(self.ora.t - lancio, 15)
        self.assertIn("riavvio già fatto prima del lancio", self.log())

    def test_16g_riavviato_prima_anche_senza_attendi(self):
        self._riavviato_fa(60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 3)
        self.assertEqual(self.inviati, [])

    def test_16h_riavvio_vecchio_non_conta(self):
        self._riavviato_fa(11 * 60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 2)
        self.assertIn("assente", self.log())

    def test_16i_altra_sessione_sul_tty_non_conta(self):
        self._riavviato_fa(60, verso="99999999-0000")
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 2)
        self.assertNotIn("già fatto", self.log())

    def test_16j_nota_nuova_non_gia_fatto(self):
        self._riavviato_fa(60)
        self.assertIsNotNone(self.r.riavviato_prima("PROVA-A", TTY, self.ora.t))
        self.nota(fa_s=10, nome="PROVA-A")  # l'agente ha scritto un'altra nota: si riavvia davvero (non «già fatto»)
        self.assertIsNone(self.r.riavviato_prima("PROVA-A", TTY, self.ora.t))

    def test_17_doppia_attesa(self):
        vero = carica(self.home)  # g_altri vera, con ps finto
        ps = "  1 /sbin/launchd\n 777 python3 /x/riavvia.py SUPERAGENTE /dev/ttys002 --sup --attendi 15\n"
        fake = types.SimpleNamespace(run=lambda cmd, **k: types.SimpleNamespace(stdout=ps if "-A" in cmd else "1"),
                                     SubprocessError=Exception)
        vero.subprocess = fake
        vero.antenati = lambda: {os.getpid()}
        self.assertIn("pid 777", vero.g_altri(TTY))
        self.assertIsNone(vero.g_altri("/dev/ttys005"))
        self.r.g_altri = vero.g_altri
        self.stato = "idle"
        self.nota(fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 2)
        self.assertEqual(self.inviati, [])

    def test_18_blocco_5_minuti(self):
        self.stato = "idle"
        self.nota(fa_s=60)
        self.trascrivi(FINE)
        self.r.blocca(TTY, "ALTRO")
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 2)
        self.assertEqual(self.inviati, [])
        self.ora.t += 301
        self.nota(fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)

    def _blocco(self, pid, ok=False):
        os.makedirs(self.r.BLOCCHI, exist_ok=True)
        with open(os.path.join(self.r.BLOCCHI, "ttys002.json"), "w") as f:
            json.dump({"t": self.ora.t - 220, "nome": "SUPERAGENTE", "pid": pid, **({"ok": True} if ok else {})}, f)

    def test_18b_blocco_di_riavvio_fallito_non_vale(self):
        """23/11: FALLITO 19:27:37, rilancio 19:28:16 «già un riavvio 220 s fa: aspetta 300 s». Processo morto e
        nessun RIAVVIATO → il blocco non vale; riavvio verificato (ok) → vale; processo vivo → vale."""
        self.stato = "idle"
        self.nota(fa_s=60)
        self.trascrivi(FINE)
        morto = subprocess.Popen(["true"]); morto.wait()
        self._blocco(morto.pid, ok=True)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 2)
        vivo = subprocess.Popen(["sleep", "30"]); self.addCleanup(vivo.kill)
        self._blocco(vivo.pid)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 2)
        self.assertEqual(self.inviati, [])
        self._blocco(morto.pid)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        self.r.blocca(TTY, "SUPERAGENTE")  # riuscito: blocco_ok lo segna e resta per i 5 minuti anche a processo finito
        self.r.blocco_ok(TTY)
        with open(os.path.join(self.r.BLOCCHI, "ttys002.json")) as f:
            b = json.load(f)
        self.assertTrue(b["ok"])
        self.assertEqual(b["pid"], os.getpid())

    def test_17b_secondo_riavvio_esce_subito(self):
        """23/11: guardia + SUP sullo stesso tty, il secondo aspettava 300 s. Con --attendi esce subito con 3."""
        self.r.g_altri = lambda tty: "altro riavvio in attesa per ttys002: pid 777"
        self.r.avvio_pid = lambda pid: 100.0 if pid == 777 else 200.0
        self.stato = "idle"
        self.nota(fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "5"), 3)
        self.assertEqual(self.inviati, [])
        self.assertIn("GIÀ IN CORSO SUPERAGENTE", self.log())
        self.r.avvio_pid = lambda pid: 200.0  # partiti nello stesso secondo: nessuno esce subito
        self.assertIsNone(self.r.altro_in_corso(TTY))
        self.r.g_altri = lambda tty: None
        self.assertIsNone(self.r.altro_in_corso(TTY))

    def test_19_sequenza_sup_completa_con_sottofondo(self):
        """Il caso di oggi da cima a fondo: busy per il sottofondo, turno finito → /clear → la trascrizione nuova
        (local_command) resta busy per il sottofondo → /riparti, una volta sola, in quest'ordine."""
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        nuovo = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo == "/clear":
                self.sid = nuovo
                self.trascrivi(CLEAR, fa_s=0, sid=nuovo)
            else:
                self.simula(testo)
            return True
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 0)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/riparti superagente"])
        self.assertIn("RIAVVIATO SUPERAGENTE ttys002", self.log())

    def test_20_dopo_clear_turno_vero_niente_riparti(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)

        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo == "/clear":  # qualcuno scrive subito nella sessione pulita: turno vero
                self.sid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
                self.trascrivi(CLEAR + TOOL_APERTO, fa_s=0, sid=self.sid)
            return True
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 5)  # 24/11: era 2, ma 2 = niente scritto
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear"])
        self.assertIn("DOPO /clear", self.log())

    def test_21_cron_a_meta_attesa_niente_invio_nel_buco(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        lancio, fasi = self.ora.t, []
        guardie_vere = self.r.guardie

        def guardie(*a, **k):  # prima verifica: verde subito → invio. Qui il cron parte proprio prima del controllo
            if not fasi:
                fasi.append("cron")
                self.trascrivi(CRON, fa_s=0)
            elif self.ora.t - lancio >= 60 and fasi == ["cron"]:
                fasi.append("fine")
                self.trascrivi(CRON + FINE[1:], fa_s=30)
            return guardie_vere(*a, **k)
        self.r.guardie = guardie
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "15"), 0)
        self.assertEqual(fasi, ["cron", "fine"])
        self.assertGreaterEqual(self.inviati[0][2] - lancio, 60)  # niente invio mentre il cron lavorava

    def test_22_log_attesa_senza_doppioni(self):
        self.nota(fa_s=60)
        self.trascrivi(TOOL_APERTO, fa_s=0)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1"), 2)
        righe = [l for l in self.log().splitlines() if " ATTESA " in l]
        # «scritta 0 s fa», «10 s fa»… e poi «ultima voce…»: al massimo 2 tipi, non una riga ogni 10 s
        self.assertLessEqual(len(righe), 2, righe)
        self.assertIn("RIFIUTATO", self.log())



class SchedeMorte(unittest.TestCase):
    """SUP 22/12: dead tabs «[Processo completato]» on a reused tty were read instead of the live agent (exit 8).
    Every AppleScript lookup by tty must skip tabs with no process (not busy: after /exit an idle shell is busy = false, failed restarts 22/12 21:37). Real check: tests/e2e_schede_morte.py."""

    def test_ricerca_per_tty_solo_schede_vive(self):
        rv = carica(tempfile.mkdtemp())
        for nome in ("APPLESCRIPT", "LEGGI_SCHEDA"):
            righe = [r for r in getattr(rv, nome) if "tty of t is" in r]
            self.assertTrue(righe, nome)
            for r in righe:  # dead tab out; live tab in, also idle after /exit (busy = false: failed restarts 22/12 21:37)
                cond = r.split(" and ", 1)[1].split(" then")[0]
                for busy, n, viva in ((False, 0, False), (False, 2, True), (True, 4, True)):
                    py = cond.replace("(count of processes of t)", str(n)).replace("busy of t", str(busy))
                    self.assertNotIn(" of ", py, nome + ": unknown condition " + cond)
                    self.assertEqual(eval(py, {"__builtins__": {}}), viva, f"{nome} busy={busy} processes={n}")


class Integrazione(unittest.TestCase):
    """Le trascrizioni vere dell'11/11 sul Mac (saltato altrove)."""

    def voci(self, sid, fino=None):
        f = glob.glob(os.path.join(CASA_VERA, ".claude", "projects", "*", f"{sid}.jsonl"))
        if not f:
            self.skipTest(f"trascrizione {sid[:8]} non presente")
        out = []
        with open(f[0], encoding="utf-8", errors="replace") as h:
            for r in h:
                try:
                    d = json.loads(r)
                except ValueError:
                    continue
                if fino and d.get("timestamp") and d["timestamp"] > fino:
                    break
                out.append(d)
        return out

    def test_23_sup_fermo_alle_17_46(self):
        r = carica(CASA_VERA)
        voci = self.voci("e9e064be-fdfa-4ce9-8778-bbbccf112b04", fino="2026-11-11T16:47:00Z")
        self.assertEqual(r.stato_voci(voci)[0], True)

    def test_24_sup_cron_alle_17_48_al_lavoro(self):
        r = carica(CASA_VERA)
        voci = self.voci("e9e064be-fdfa-4ce9-8778-bbbccf112b04", fino="2026-11-11T16:48:16Z")
        self.assertEqual(r.stato_voci(voci)[0], False)

    def test_25_sup_dopo_clear_alle_17_53(self):
        r = carica(CASA_VERA)
        f = glob.glob(os.path.join(CASA_VERA, ".claude", "projects", "*", "f9ff74b0*.jsonl"))
        if not f:
            self.skipTest("trascrizione dopo /clear non presente")
        voci = self.voci(os.path.basename(f[0])[:-6], fino="2026-11-11T16:53:30Z")
        self.assertEqual(r.stato_voci(voci, dopo_clear=True)[0], True)


class Casella(Base):
    """Fallimento dell'11/11 19:40: avanzo nella casella → «rit/clear» messaggio normale. Logica pura (sessione finta)."""

    def setUp(self):
        super().setUp()
        self.stato = "idle"
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)

    def guasto(self, quanti):
        """I primi `quanti` /clear arrivano come «rit/clear» (messaggio normale, stesso sid); poi funzionano."""
        conta = []

        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo == "/clear" and len(conta) < quanti:
                conta.append(1)
                self.trascrivi_aggiungi([{"type": "user", "message": {"content": "rit/clear"}},
                                         {"type": "assistant", "message": {"content": [{"type": "text", "text": "?"}]}},
                                         {"type": "system", "subtype": "turn_duration"}])
            else:
                self.simula(testo)
            return True
        self.r.scrivi = scrivi

    def test_26_rit_clear_due_volte_niente_riparti(self):
        self.guasto(2)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 4)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/clear"])
        self.assertIn("arrivato come messaggio normale", self.log())
        self.assertIn("FALLITO SUPERAGENTE", self.log())
        self.assertNotIn("RIAVVIATO", self.log())

    def test_27_rit_clear_una_volta_poi_ok(self):
        self.guasto(1)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/clear", "/riparti superagente"])
        self.assertIn("CLEAR OK", self.log())
        self.assertIn("RIAVVIATO SUPERAGENTE ttys002: verificato", self.log())

    def test_28_clear_senza_effetto_niente_riparti(self):
        def scrivi(tty, testo, prova, svuota=0):  # nessun segno, sid uguale: non partito
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            return True
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 4)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/clear"])

    def test_29_clear_in_coda_dietro_un_cron(self):
        """Il cron entra nello stesso istante: /clear resta in coda finché la sessione lavora, poi parte."""
        self.stato = "busy"
        self.trascrivi(FINE, fa_s=60)
        vero = self.r.scrivi

        def scrivi(tty, testo, prova, svuota=0):
            if testo == "/clear":
                self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
                self.trascrivi(CRON, fa_s=0)
                parte = self.ora.t + 90

                def gancio(o):
                    if o.t >= parte and self.stato == "busy":
                        self.stato = "idle"
                        self.simula("/clear")
                self.ora.gancio = gancio
                return True
            return vero(tty, testo, prova, svuota)
        self.r.scrivi = scrivi
        guardie = self.r.guardie
        self.r.guardie = lambda *a, **k: None  # verde al lancio (il cron arriva dopo)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        self.r.guardie = guardie
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/riparti superagente"])

    def test_30_casella_non_svuotabile_niente_invio(self):
        self.r.pulisci = lambda tty, prova: False
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 4)
        self.assertEqual(self.inviati, [])
        self.assertIn("NON mandato", self.log())

    def test_31_riparti_come_messaggio_poi_ok(self):
        conta = []

        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo.startswith("/riparti") and not conta:
                conta.append(1)
                self.trascrivi_aggiungi([{"type": "user", "message": {"content": "x/riparti superagente"}},
                                         {"type": "system", "subtype": "turn_duration"}])
            else:
                self.simula(testo)
            return True
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        self.assertEqual([t for _, t, _ in self.inviati], ["/clear", "/riparti superagente", "/riparti superagente"])
        self.assertIn("RIPARTI NON RIUSCITO", self.log())

    def test_32_segno_sullo_schermo(self):
        S = self.r.SEGNO
        self.assertTrue(self.r.casella_col_segno([f" {S}", "  ", ""]))
        self.assertFalse(self.r.casella_col_segno([f" rit{S}", ""]))
        self.assertFalse(self.r.casella_col_segno([" rit", f" {S}"]))
        self.assertFalse(self.r.casella_col_segno([f" {S}", " avanzo"]))
        self.assertFalse(self.r.casella_col_segno(None))

    def test_33_leggi_casella_ultima(self):
        schermo = "❯ vecchio messaggio\nrisposta\n──── X ─\n❯ " + self.r.SEGNO + "\n  \n─────\n  stato\n"
        with mock.patch.object(self.r.subprocess, "run", return_value=types.SimpleNamespace(stdout=schermo)):
            self.assertEqual(self.r.leggi_casella(TTY), [" " + self.r.SEGNO, "  "])
        with mock.patch.object(self.r.subprocess, "run", return_value=types.SimpleNamespace(stdout="niente")):
            self.assertIsNone(self.r.leggi_casella(TTY))

    def test_34_blocchi_corti(self):
        """Oltre ~60 caratteri un do script diventa incolla (misurato 11/11 19:47): i blocchi restano corti."""
        self.assertLessEqual(len(self.r.SVUOTA * 8 + self.r.SEGNO + "\\"), 40)
        self.assertLessEqual(len(self.r.SVUOTA * 8 + "/riparti superagente"), 40)

    def test_35_variabili_prova(self):
        with mock.patch.dict(os.environ, {"RIAVVIA_BLOCCO_S": "0", "RIAVVIA_NOTA_MAX_S": "30"}):
            r = carica(self.home)
        self.assertEqual((r.BLOCCO_S, r.NOTA_MAX_S), (0, 30))
        self.assertEqual((self.r.BLOCCO_S, self.r.NOTA_MAX_S), (300, 600))
        self.assertEqual(self.lancia("PROVA-X", TTY, "--sup"), 1)


class Agente(Base):
    """Ramo agente: /exit, poi «cd … && claude -n NOME … "/riparti NOME"», con verifica della sessione nuova."""

    def setUp(self):
        super().setUp()
        self.stato = "idle"
        self.nota(fa_s=60, nome="PROVA-A")
        self.trascrivi(FINE, fa_s=60)
        self.r.claude_su = lambda tty: self.vivo
        self.vivo = True

    def scrivi_agente(self, parte):
        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo == "/exit":
                self.vivo = False
            elif testo.startswith("cd ") and parte:
                self.sid = "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee"
                self.trascrivi([], fa_s=0)
                self.trascrivi_aggiungi([{"type": "user", "message": {"content": "<command-name>/riparti</command-name>"}}])
            return True
        self.r.scrivi = scrivi

    def test_36_agente_verificato(self):
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertEqual([t for _, t, _ in self.inviati][0], "/exit")
        self.assertIn("RIAVVIATO PROVA-A ttys002: verificato", self.log())

    def test_37_agente_non_ripartito(self):
        self.scrivi_agente(False)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 5)
        self.assertIn("FALLITO PROVA-A", self.log())

    def test_38_agente_casella_sporca_niente_exit(self):
        self.scrivi_agente(True)
        self.r.pulisci = lambda tty, prova: False
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 2)
        self.assertEqual(self.inviati, [])

    # G1-B5-model (SUP 14/11): rilancio col modello della sessione vecchia, letto dalla trascrizione
    def cd_inviato(self):
        return [t for _, t, _ in self.inviati if t.startswith("cd ")][0]

    def test_39a_modello_della_sessione(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": [{"type": "text", "text": "x"}]}}
        sint = {"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "y"}]}}
        self.trascrivi([haiku, sint] + FINE, fa_s=60)
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("--model claude-haiku-5-5 ", self.cd_inviato())
        self.assertNotIn("MODELLO PROVA-A", self.log())

    def test_39g_suggerimenti_spenti(self):
        # 19/12: il suggerimento grigio letto da fuori sembra testo dell'utente
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("&& CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false claude -n PROVA-A ", self.cd_inviato())

    def test_39h_senza_artifact(self):
        # 19/12: tolti solo a chi ha NOME.senza-artifact, e tutti insieme
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertNotIn("rtifact", self.cd_inviato())
        self.assertEqual(self.r.senza_artifact("PROVA-A"), "")
        open(os.path.join(self.r.PASSAGGI, "PROVA-A.senza-artifact"), "w").close()
        self.assertEqual(self.r.senza_artifact("PROVA-A"), self.r.ARTIFACT)
        self.assertEqual(self.r.senza_artifact("PROVA-B"), "")

    def test_39hb_senza_artifact_nel_comando(self):
        open(os.path.join(self.r.PASSAGGI, "PROVA-A.senza-artifact"), "w").close()
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("NotebookEdit,mcp__claude-artifacts,Artifact,ArtifactComments,ArtifactData,ArtifactCheck ", self.cd_inviato())

    def test_39b_modello_non_letto_predefinito_e_log(self):
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertNotIn("--model", self.cd_inviato())
        self.assertIn("MODELLO PROVA-A ttys002: non letto", self.log())

    def test_39c_extra_con_model_vince(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        self.scrivi_agente(True)
        with mock.patch.dict(os.environ, {"RIAVVIA_EXTRA": "--model sonnet"}):
            self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("--model sonnet ", self.cd_inviato())
        self.assertNotIn("haiku", self.cd_inviato())

    def test_39d_modello_strano_rifiutato(self):
        cattivo = {"type": "assistant", "message": {"model": "claude-x; rm -rf ~", "content": []}}
        self.trascrivi([cattivo] + FINE, fa_s=60)
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertNotIn("--model", self.cd_inviato())

    # SUP 15/11: --model da riga di comando per qualunque agente (non solo PROVA-)
    def test_39e_opzione_model_agente_qualunque(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "sonnet"), 0)
        self.assertIn("--model sonnet ", self.cd_inviato())
        self.assertNotIn("haiku", self.cd_inviato())
        self.assertIn("scelto da riga di comando", self.log())

    def test_39f_opzione_model_vince_su_extra(self):
        self.scrivi_agente(True)
        with mock.patch.dict(os.environ, {"RIAVVIA_EXTRA": "--settings s.json --model haiku"}):
            self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "claude-sonnet-5-5"), 0)
        cd = self.cd_inviato()
        self.assertIn("--settings s.json --model claude-sonnet-5-5 ", cd)
        self.assertNotIn("haiku", cd)
        self.assertEqual(cd.count("--model"), 1)

    def test_39g_opzione_model_non_valida(self):
        self.scrivi_agente(True)
        for m in (["--model", "x; rm -rf ~"], ["--model"], ["--model", "--prova"]):
            self.inviati.clear()
            self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", *m), 1)
            self.assertEqual(self.inviati, [])

    # SUP 15/11 lavoro 3: preferenza persistente NOME.modello (la guardia rilanciava su opus dalla trascrizione)
    def pref(self, nome="PROVA-A"):
        return os.path.join(self.r.PASSAGGI, f"{nome}.modello")

    def test_39i_model_fissa_preferenza(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "sonnet"), 0)
        with open(self.pref()) as h:
            self.assertEqual(h.read(), "sonnet\n")
        self.assertEqual(self.r.preferenza("PROVA-A"), "sonnet")  # il riavvio dopo senza --model: test_39j
        self.assertIn("preferenza fissata sonnet", self.log())

    def test_39j_preferenza_vince_su_trascrizione(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        os.makedirs(self.r.PASSAGGI, exist_ok=True)
        with open(self.pref(), "w") as h:
            h.write("sonnet\n")
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("--model sonnet ", self.cd_inviato())
        self.assertNotIn("haiku", self.cd_inviato())
        self.assertIn("(preferenza NOME.modello)", self.log())

    def test_39k_preferenza_non_valida_ignorata(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        os.makedirs(self.r.PASSAGGI, exist_ok=True)
        with open(self.pref(), "w") as h:
            h.write("x; rm -rf ~\n")
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("--model claude-haiku-5-5 ", self.cd_inviato())
        self.assertIn("non valido", self.log())

    def test_39l_model_auto_toglie_preferenza(self):
        haiku = {"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": []}}
        self.trascrivi([haiku] + FINE, fa_s=60)
        os.makedirs(self.r.PASSAGGI, exist_ok=True)
        with open(self.pref(), "w") as h:
            h.write("sonnet\n")
        self.scrivi_agente(True)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "auto"), 0)
        self.assertFalse(os.path.exists(self.pref()))
        self.assertIn("--model claude-haiku-5-5 ", self.cd_inviato())

    def test_39m_prova_non_scrive_preferenza(self):
        self.scrivi_agente(True)
        self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "sonnet", "--prova")
        self.assertFalse(os.path.exists(self.pref()))

    def test_39n_model_non_valido_non_scrive(self):
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--model", "a b"), 1)
        self.assertFalse(os.path.exists(self.pref()))

    def test_39i_sup_solo_coordinatori(self):
        # 12/12 (SUP-2): --sup vale per SUPERAGENTE e SUPERAGENTE-2, non per un agente qualunque
        motivi = []

        def esci(m, c=0):
            motivi.append(m)
            raise SystemExit(c)
        with mock.patch.object(self.r, "esci", esci):
            self.assertEqual(self.lancia("APP", TTY, "--sup"), 1)
            self.assertIn("--sup solo con", motivi[-1])
            for nome in ("SUPERAGENTE-2", "superagente-2", "SUPERAGENTE"):
                motivi.clear()
                try:
                    self.lancia(nome, TTY, "--sup")
                except AssertionError:
                    pass   # nessun SystemExit: è andato oltre il controllo del nome
                self.assertFalse(any("--sup solo con" in m for m in motivi), (nome, motivi))
        self.assertEqual(self.inviati[:0], [])

    def test_39h_opzione_model_con_sup_rifiutata(self):
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--model", "sonnet"), 1)
        self.assertEqual(self.inviati, [])



class Muto(Base):
    """Blocco del 13/11 20:07: osascript appeso 15 s → riavvia.py moriva senza togliere il blocco del tty."""

    def setUp(self):
        super().setUp()
        self.stato = "idle"
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        self.r.scrivi = self.scrivi_vero
        self.chiamate = []
        self.rispondi = []  # per ogni chiamata osascript: "ok" oppure None (= timeout)

    def run_finto(self, cmd, **kw):
        self.chiamate.append(cmd)
        esito = self.rispondi.pop(0) if self.rispondi else None
        if esito is None:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return types.SimpleNamespace(stdout=esito + "\n", stderr="", returncode=0)

    def blocco(self):
        return os.path.exists(os.path.join(self.r.BLOCCHI, "ttys002.json"))

    def lancia_muto(self, *argv):
        with mock.patch.object(self.r.subprocess, "run", self.run_finto):
            return self.lancia(*argv)

    def test_40_timeout_al_primo_invio_blocco_tolto(self):
        self.assertEqual(self.lancia_muto("SUPERAGENTE", TTY, "--sup"), 7)
        self.assertFalse(self.blocco())
        self.assertIn("Terminal non risponde da 15 s", self.log())
        self.assertIn("FALLITO SUPERAGENTE ttys002", self.log())
        self.assertIn("SBLOCCATO ttys002", self.log())
        self.assertIsNone(self.r.g_blocco(TTY))  # un nuovo riavvio può partire subito

    def test_41_timeout_dopo_un_invio_blocco_resta(self):
        self.rispondi = ["ok"]  # /clear arriva, poi Terminal non risponde più
        self.r.attendi_clear = lambda *a: (None, "finto")
        self.r.attendi_ferma = lambda *a: None
        self.assertEqual(self.lancia_muto("SUPERAGENTE", TTY, "--sup"), 7)
        self.assertTrue(self.blocco())
        self.assertNotIn("SBLOCCATO", self.log())

    def test_42_agente_timeout_su_exit(self):
        self.r.g_sottofondo = lambda *a: None
        self.nota(fa_s=60, nome="PROVA-X")
        self.assertEqual(self.lancia_muto("PROVA-X", TTY, self.home), 7)
        self.assertFalse(self.blocco())

    def test_43_leggi_schermo_timeout_lista_vuota_e_log(self):
        with mock.patch.object(self.r.subprocess, "run", self.run_finto):
            self.assertEqual(self.r.leggi_schermo(TTY), [])
        self.assertIn("lettura dello schermo", self.log())

    def test_44_altra_eccezione_senza_invii_blocco_tolto(self):
        self.r.comando = mock.Mock(side_effect=RuntimeError("guasto"))
        with self.assertRaises(RuntimeError), mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.r.main(["SUPERAGENTE", TTY, "--sup"])
        self.assertFalse(self.blocco())

    def test_45_prova_niente_blocco_niente_osascript(self):
        self.assertEqual(self.lancia_muto("SUPERAGENTE", TTY, "--sup", "--prova"), 0)
        self.assertEqual(self.chiamate, [])



class Ferma(Base):
    """G1 B4 (13/11): passo h (TaskStop + CronDelete, NOME.pronto) e passo i (doppioni dopo /riparti)."""
    con_ferma = True

    def setUp(self):
        super().setUp()
        self.stato = "idle"
        self.vivo = True
        self.figli = []            # figli in sottofondo che restano dopo FERMA
        self.risponde = True       # la sessione scrive NOME.pronto
        self.altre = []            # sessioni con lo stesso nome su altri tty
        self.r.claude_su = lambda tty: self.vivo
        self.r.leggi_casella = lambda tty: None
        self.r.figli_lavoro = lambda pid: self.figli
        self.r.tty_di = lambda pid: {4242: "ttys002"}.get(pid) or next((a["tty"] for a in self.altre if a["pid"] == pid and a["vivo"]), "")
        self.r.sessione = lambda nome: ([{"name": nome, "pid": 4242, "status": self.stato, "sessionId": self.sid}] +
                                        [dict(a, name=a.get("name", nome)) for a in self.altre if a["vivo"]])
        self.chiusi = []
        finto = types.ModuleType("doppia")

        def chiudi(tty):
            self.chiusi.append(tty)
            for a in self.altre:
                if a["tty"] == tty and a.get("sola", True):
                    a["vivo"] = False
                    return True, "chiusura chiesta"
            return False, f"{tty} sta in una finestra con altre schede: non chiusa"
        finto.chiudi = chiudi
        sys.modules["doppia"] = finto
        self.addCleanup(sys.modules.pop, "doppia", None)

    def prepara(self, nome):
        self.nome = nome
        self.nota(fa_s=60, nome=nome)
        self.trascrivi(FINE, fa_s=60)

        def scrivi(tty, testo, prova, svuota=0):
            self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
            if testo.startswith(self.r.TESTO_FERMA) and self.risponde:
                with open(os.path.join(self.home, ".claude", "passaggi", f"{nome}.pronto"), "w") as f:
                    f.write("task b1 coda\ncron c1 giro\nfine\n")
            elif testo == "/exit":
                self.vivo = False
            elif testo.startswith("cd "):
                self.sid = "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee"
                self.trascrivi([], fa_s=0)
                self.trascrivi_aggiungi([{"type": "user", "message": {"content": "<command-name>/riparti</command-name>"}}])
            else:
                self.simula(testo)
            return True
        self.r.scrivi = scrivi

    def inviati_testi(self):
        return [t for _, t, _ in self.inviati]

    def test_50_agente_ferma_poi_exit(self):
        self.prepara("PROVA-A")
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertEqual(self.inviati_testi()[:2], [self.r.TESTO_FERMA + " PROVA-A", "/exit"])
        self.assertIn("FERMA OK PROVA-A ttys002: task b1 coda | cron c1 giro | fine", self.log())
        with open(self.r.FERMA_MD, encoding="utf-8") as f:
            self.assertIn("CronDelete", f.read())

    def test_51_niente_pronto_niente_exit(self):
        self.prepara("PROVA-A")
        self.risponde = False
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 8)
        self.assertNotIn("/exit", self.inviati_testi())
        self.assertIn("nessun PROVA-A.pronto", self.log())

    def test_52_pronto_vecchio_non_vale(self):
        self.prepara("PROVA-A")
        self.risponde = False
        p = os.path.join(self.home, ".claude", "passaggi", "PROVA-A.pronto")
        with open(p, "w") as f:
            f.write("fine\n")
        os.utime(p, (self.ora.t - 600, self.ora.t - 600))
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 8)

    def test_52b_pronto_vecchio_uguale_tolto_prima(self):
        """23/11 VISIBILITA: .pronto «fine» già lì, l'agente lo legge, è uguale e non lo riscrive → FALLITO dopo 180 s.
        Ora riavvia.py lo toglie prima di FERMA: l'agente che scrive solo se manca lo crea nuovo."""
        self.prepara("PROVA-A")
        p = os.path.join(self.home, ".claude", "passaggi", "PROVA-A.pronto")
        with open(p, "w") as f:
            f.write("fine\n")
        os.utime(p, (self.ora.t - 600, self.ora.t - 600))
        scrivi0 = self.r.scrivi

        def scrivi(tty, testo, prova, svuota=0):
            if testo.startswith(self.r.TESTO_FERMA) and os.path.exists(p):  # l'agente pigro: c'è già, non riscrive
                self.inviati.append((self.r.tty_corto(tty), testo, self.ora.t))
                return True
            return scrivi0(tty, testo, prova, svuota)
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertIn("FERMA OK PROVA-A", self.log())
        with open(self.r.FERMA_MD, encoding="utf-8") as f:
            self.assertIn("anche se esiste già", f.read())

    def test_53_agente_figli_rimasti_niente_exit(self):
        self.prepara("PROVA-A")
        self.figli = ["zsh 999"]
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 8)
        self.assertNotIn("/exit", self.inviati_testi())

    def test_54_sup_figli_rimasti_va_avanti(self):
        self.prepara("SUPERAGENTE")
        self.figli = ["zsh 999"]
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        self.assertEqual(self.inviati_testi()[:2], [self.r.TESTO_FERMA + " SUPERAGENTE", "/clear"])
        self.assertIn("VIVI DOPO FERMA SUPERAGENTE", self.log())

    def test_55_figli_prima_non_bloccano_le_guardie(self):
        self.prepara("PROVA-A")
        self.assertIsNone(self.r.guardie("PROVA-A", TTY, uscita=False))

    def test_56_doppione_fermo_chiuso(self):
        self.prepara("PROVA-A")
        self.altre = [{"pid": 777, "tty": "ttys009", "status": "idle", "vivo": True, "name": "PROVA-A (2)"}]
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertEqual(self.chiusi, ["ttys009"])
        self.assertIn("DOPPIONE PROVA-A (2) pid 777 su ttys009", self.log())

    def test_57_doppione_occupato_non_chiuso(self):
        self.prepara("PROVA-A")
        self.altre = [{"pid": 777, "tty": "ttys009", "status": "busy", "vivo": True}]
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 9)
        self.assertEqual(self.chiusi, [])

    def test_58_doppione_in_finestra_con_altre_schede(self):
        self.prepara("PROVA-A")
        self.altre = [{"pid": 777, "tty": "ttys009", "status": "idle", "vivo": True, "sola": False}]
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 9)

    def test_62_away_summary_dopo_fine_turno(self):  # prova B4 22:38: rifiutata una sessione ferma
        ok, _ = self.r.stato_voci(FINE + [{"type": "system", "subtype": "away_summary"}])
        self.assertTrue(ok)
        ok, _ = self.r.stato_voci([{"type": "user", "message": {"content": "x"}}, {"type": "system", "subtype": "away_summary"}])
        self.assertFalse(ok)

    def test_63_sup_non_cancella_i_cron(self):
        self.prepara("SUPERAGENTE")
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup"), 0)
        with open(self.r.FERMA_MD, encoding="utf-8") as f:
            t = f.read()
        self.assertNotIn("CronDelete", t)
        self.assertIn("I cron NON si toccano", t)

    def test_59_stesso_nome(self):
        f = self.r.stesso_nome
        self.assertTrue(f("PROVA-A", "prova-a"))
        self.assertTrue(f("PROVA-A (2)", "PROVA-A"))
        self.assertFalse(f("PROVA-A-2", "PROVA-A"))
        self.assertFalse(f("PROVA-A (x)", "PROVA-A"))
        self.assertFalse(f("PROVA-AB", "PROVA-A"))

    def test_60_senza_ferma(self):
        self.prepara("PROVA-A")
        self.con_ferma = False
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        self.assertFalse([x for x in self.inviati_testi() if x.startswith(self.r.TESTO_FERMA)])

    def test_61_testo_ferma_corto(self):
        self.assertLessEqual(len(self.r.TESTO_FERMA), 44)

    def test_64_il_nome_arriva_nel_messaggio(self):
        """24/11 PROVA-RITENTO: la sessione non aveva scritto la nota, non sapeva il suo nome, niente .pronto → uscita 8.
        Qui la sessione finta sa solo ciò che legge nel messaggio."""
        self.prepara("PROVA-A")
        scrivi0 = self.r.scrivi
        self.risponde = False

        def scrivi(tty, testo, prova, svuota=0):
            ok = scrivi0(tty, testo, prova, svuota)
            if testo.startswith(self.r.TESTO_FERMA + " "):
                nome = testo[len(self.r.TESTO_FERMA) + 1:]
                with open(os.path.join(self.home, ".claude", "passaggi", f"{nome}.pronto"), "w") as f:
                    f.write("fine\n")
            return ok
        self.r.scrivi = scrivi
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 0)
        with open(self.r.FERMA_MD, encoding="utf-8") as f:
            self.assertIn("parola dopo FERMA.md", f.read())

    def test_65_testo_ferma_mai_oltre_60(self):
        for n in ("METODO", "COLLAUDO-REGIA", "X" * 16):
            self.assertEqual(self.r.testo_ferma(n), f"{self.r.TESTO_FERMA} {n}")
            self.assertLessEqual(len(self.r.testo_ferma(n)), 60)
        self.assertEqual(self.r.testo_ferma("X" * 17), self.r.TESTO_FERMA)  # troppo lungo: come prima, nome dalla nota


class SottoAgenti(Base):
    """24/11: sotto-agente fermato con TaskStop (ultima voce «[Request interrupted…», meta senza finished) contato come
    «forse vivo» per 30 min → riavvio rifiutato. La prova che è concluso è la task-notification nel padre."""
    ID = "a2385022b5f7c1712"

    def quando(self, fa_s):
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.ora.t - fa_s))

    def sotto(self, ultima, fa_s, ident=None):
        d = os.path.join(self.home, ".claude", "projects", "p", self.sid, "subagents")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"agent-{ident or self.ID}.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(dict(ultima, timestamp=self.quando(fa_s))) + "\n")
        with open(p[:-len(".jsonl")] + ".meta.json", "w") as f:
            json.dump({"agentType": "general-purpose"}, f)
        os.utime(p, (self.ora.t - fa_s, self.ora.t - fa_s))

    def notifica(self, stato, fa_s, ident=None, **altro):
        c = f"<task-notification>\n<task-id>{ident or self.ID}</task-id>\n<status>{stato}</status>\n</task-notification>"
        return dict({"type": "queue-operation", "operation": "enqueue", "timestamp": self.quando(fa_s), "content": c}, **altro)

    INTERROTTO = {"type": "user", "message": {"content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}}

    def esito(self):
        return self.r.sottoagenti(self.sid)

    def test_80_fermato_concluso(self):
        for stato in ("killed", "completed", "failed"):
            with self.subTest(stato):
                self.sotto(self.INTERROTTO, 300)
                self.trascrivi(FINE + [self.notifica(stato, 300)])
                self.assertEqual(self.esito(), ([], []))
        self.sotto(self.INTERROTTO, 30)  # scritto da poco: con la notifica è concluso lo stesso
        self.trascrivi(FINE + [self.notifica("killed", 30)])
        self.assertEqual(self.esito(), ([], []))

    def test_81_senza_notifica_dubbio(self):
        self.sotto(self.INTERROTTO, 300)
        self.trascrivi(FINE)
        self.assertEqual(len(self.esito()[1]), 1)

    def test_82_ripreso_dopo_la_notifica_vivo(self):
        self.sotto({"type": "user", "message": {"content": "riprendi"}}, 20)
        self.trascrivi(FINE + [self.notifica("killed", 300)])
        self.assertEqual(len(self.esito()[0]), 1)

    def test_83_ripreso_e_rifermato_concluso(self):
        self.sotto(self.INTERROTTO, 20)
        self.trascrivi(FINE + [self.notifica("killed", 300), self.notifica("killed", 19)])
        self.assertEqual(self.esito(), ([], []))

    def test_84_notifica_di_un_altro_o_senza_esito_non_vale(self):
        self.sotto(self.INTERROTTO, 300)
        for v in (self.notifica("killed", 300, ident="altro"), self.notifica("running", 300), self.notifica("killed", 300, operation="remove")):
            self.trascrivi(FINE + [v])
            self.assertEqual(len(self.esito()[1]), 1, v)

    def test_85_testo_copiato_in_un_risultato_non_vale(self):
        """Una notifica stampata da un comando (grep di una trascrizione) è un tool_result, non una notifica."""
        self.sotto(self.INTERROTTO, 300)
        c = self.notifica("killed", 1)["content"]
        self.trascrivi(FINE + [{"type": "user", "timestamp": self.quando(1), "message": {"content": [{"type": "tool_result", "content": c}]}}])
        self.assertEqual(len(self.esito()[1]), 1)
        # accodato, ma dentro un messaggio di qualcuno: non comincia con la notifica
        self.trascrivi(FINE + [self.notifica("killed", 1, content="guarda: " + c)])
        self.assertEqual(len(self.esito()[1]), 1)

    def test_86_due_agenti_uno_vivo(self):
        self.sotto(self.INTERROTTO, 300)
        self.sotto({"type": "user", "message": {"content": "x"}}, 10, ident="b9")
        self.trascrivi(FINE + [self.notifica("killed", 300)])
        vivi, dubbi = self.esito()
        self.assertEqual((len(vivi), dubbi), (1, []))
        self.assertIn("b9", vivi[0])

    def test_87_riavvio_parte_con_agente_fermato(self):
        self.stato = "idle"
        self.nota(fa_s=60)
        self.sotto(self.INTERROTTO, 300)
        self.trascrivi(FINE + [self.notifica("killed", 300)] + FINE)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1"), 0)


class Prima(Base):
    """24/11: --prima = comando lanciato a guardie verdi, subito prima di FERMA (la pausa della Regia: prima partiva al
    lancio, quindi app in pausa e coordinatore fermo insieme per tutta l'attesa). --sid = sessione attesa."""

    def setUp(self):
        super().setUp()
        self.stato = "idle"
        self.segno = os.path.join(self.home, "prima.txt")
        self.prima = json.dumps([sys.executable, "-c", f"open({self.segno!r},'a').write('x')"])

    def test_90_guardie_rosse_niente_prima(self):
        self.stato = "busy"
        self.nota(fa_s=60)
        self.trascrivi(TOOL_APERTO, fa_s=0)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1", "--prima", self.prima), 2)
        self.assertFalse(os.path.exists(self.segno))

    def test_91_guardie_verdi_prima_una_volta(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1", "--prima", self.prima), 0)
        self.assertEqual(open(self.segno).read(), "x")
        self.assertEqual(self.inviati[0][1], "/clear")

    def test_92_prova_non_lancia_prima(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        self.lancia("SUPERAGENTE", TTY, "--sup", "--prova", "--prima", self.prima)
        self.assertFalse(os.path.exists(self.segno))

    def test_93_sessione_al_lavoro_durante_prima_niente_invio(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        vero = self.r.lancia_prima

        def lancia_prima(*a):
            vero(*a)
            self.stato = "busy"
            self.trascrivi(TOOL_APERTO, fa_s=0)
        self.r.lancia_prima = lancia_prima
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1", "--prima", self.prima), 2)
        self.assertEqual(self.inviati, [])
        self.assertTrue(os.path.exists(self.segno))
        self.assertIn("RIFIUTATO", self.log())

    def test_94_prima_che_fallisce_non_ferma_il_riavvio(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1", "--prima", json.dumps(["/non/esiste"])), 0)
        self.assertIn("PRIMA", self.log())

    def test_95_prima_non_valido(self):
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--prima", "rm -rf"), 1)
        self.assertEqual(self.inviati, [])

    def test_96_sid_diverso_niente_riavvio(self):
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1", "--sid", "99999999-0000"), 3)
        self.assertEqual(self.inviati, [])

    def test_97_dopo_clear_uscita_5_non_2(self):
        """Uscita 2 = niente scritto (la guardia ritenta). A contesto già svuotato deve essere 5, o si ritenta su niente."""
        self.nota(fa_s=60)
        self.trascrivi(FINE, fa_s=60)
        vero = self.r.attendi_ferma
        self.r.attendi_ferma = lambda n, t, dopo, s: "occupata" if dopo else vero(n, t, dopo, s)
        self.assertEqual(self.lancia("SUPERAGENTE", TTY, "--sup", "--attendi", "1"), 5)


class Freno(Base):
    """G27 (21/11): 2 riavvii verificati dello stesso nome in 20 min → il 3° rifiutato (uscita 10, riga FRENO)."""

    def riavviato_fa(self, fa_s, nome="PROVA-A", tty="ttys002", esito="verificato (sessione 0aaaaaaa → 0bbbbbbb, /riparti partito)"):
        self.ora.t -= fa_s
        self.r.registra(f"RIAVVIATO {nome} {tty}: {esito}")
        self.ora.t += fa_s

    def pronta(self, nome="PROVA-A", nota_fa_s=60):
        self.stato = "idle"
        self.trascrivi(FINE)
        self.nota(fa_s=nota_fa_s, nome=nome)

    def test_70_terzo_in_20_min_rifiutato(self):
        """Senza nota fresca (qui 15 min) il freno vale come prima: il 3° in 20 min è rifiutato."""
        self.riavviato_fa(15 * 60)
        self.riavviato_fa(5 * 60, tty="ttys009")  # altro tty: conta lo stesso (il nome è l'agente)
        self.pronta(nota_fa_s=15 * 60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 10)
        self.assertEqual(self.inviati, [])
        self.assertIn("FRENO PROVA-A ttys002: 2 riavvii verificati negli ultimi 20 min", self.log())

    def test_71_uno_solo_passa(self):
        self.riavviato_fa(6 * 60)
        self.pronta()
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--prova"), 0)
        self.assertNotIn("FRENO", self.log())

    def test_72_fuori_finestra_non_conta(self):
        self.riavviato_fa(25 * 60)
        self.riavviato_fa(21 * 60)
        self.pronta()
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--prova"), 0)

    def test_73_altri_nomi_e_righe_non_verificate_non_contano(self):
        self.riavviato_fa(60, nome="PROVA-AB")
        self.riavviato_fa(60, nome="ALTRO")
        self.riavviato_fa(120, esito="FALLITO (prova)")
        self.r.registra("SUPERATO PROVA-A ttys002: riavvio già fatto")
        self.assertIsNone(self.r.g_freno("PROVA-A"))

    def test_74_spento_con_zero(self):
        self.riavviato_fa(60)
        self.riavviato_fa(120)
        self.r.FRENO_N = 0
        self.assertIsNone(self.r.g_freno("PROVA-A"))

    def test_75_durante_attesa_riavvio_della_guardia(self):
        """Tetto raggiunto durante l'attesa (3 prima + 1 a metà): freno anche con la nota fresca."""
        self.riavviato_fa(10 * 60)
        self.riavviato_fa(8 * 60)
        self.riavviato_fa(6 * 60)
        self.nota(fa_s=60, nome="PROVA-A")
        self.trascrivi(FINE)
        self.stato = "busy"
        self.trascrivi(TOOL_APERTO, fa_s=0)

        def gancio(o):  # a metà attesa un altro riavvio verificato su un altro tty, poi la sessione si ferma
            if o.dormito == 20:
                self.r.registra("RIAVVIATO PROVA-A ttys009: verificato (sessione 0ccccccc → 0ddddddd, /riparti partito)")
                self.stato = "idle"
                self.trascrivi(FINE)
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--attendi", "3"), 10)
        self.assertEqual(self.inviati, [])

    def test_76_prova_dice_il_freno(self):
        self.riavviato_fa(60)
        self.riavviato_fa(120)
        self.pronta(nota_fa_s=15 * 60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--prova"), 10)

    # Eccezione nota fresca (sì utente 22/12 01:29)
    def test_77_nota_fresca_passa(self):
        self.riavviato_fa(15 * 60)
        self.riavviato_fa(5 * 60)
        self.pronta(nota_fa_s=60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--prova"), 0)
        self.assertIn("FRENO SALTATO PROVA-A ttys002: nota fresca (2 riavvii verificati negli ultimi 20 min, tetto 4)", self.log())
        self.assertNotIn("\nFRENO PROVA-A", "\n" + self.log().split("FRENO SALTATO")[0])

    def test_78_nota_letta_o_vecchia_frena(self):
        self.riavviato_fa(15 * 60)
        self.riavviato_fa(5 * 60)
        self.nota(fa_s=60, nome="PROVA-A", letta=True)  # solo la .letta: già ripartito, non è un passaggio nuovo
        self.assertIsNotNone(self.r.g_freno("PROVA-A"))
        self.nota(fa_s=11 * 60, nome="PROVA-A")  # nota non letta ma oltre NOTA_MAX_S
        self.assertIsNotNone(self.r.g_freno("PROVA-A"))
        os.remove(os.path.join(self.r.PASSAGGI, "PROVA-A.md"))
        os.symlink(os.path.join(self.r.PASSAGGI, "PROVA-A.letta.md"), os.path.join(self.r.PASSAGGI, "PROVA-A.md"))
        os.utime(os.path.join(self.r.PASSAGGI, "PROVA-A.letta.md"), (self.ora.t, self.ora.t))
        self.assertIsNotNone(self.r.g_freno("PROVA-A"))  # collegamento alla .letta fresca: non conta

    def test_79_nota_fresca_oltre_il_tetto_frena(self):
        for m in (18, 14, 9, 4):
            self.riavviato_fa(m * 60)
        self.pronta(nota_fa_s=60)
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x"), 10)
        self.assertEqual(self.inviati, [])
        self.assertIn("FRENO PROVA-A ttys002: 4 riavvii verificati negli ultimi 20 min", self.log())
        self.assertIn("tetto 4: vale anche con la nota fresca", self.log())

    def test_80_tre_con_nota_fresca_passa_il_quarto_no(self):
        for m in (18, 14, 9):
            self.riavviato_fa(m * 60)
        self.pronta(nota_fa_s=30)
        self.assertIsNone(self.r.g_freno("PROVA-A"))

    def test_81_attendi_nota_scritta_durante_l_attesa(self):
        """Con --attendi al lancio vale solo il tetto: la nota arriva a metà attesa e il riavvio passa."""
        self.riavviato_fa(15 * 60)
        self.riavviato_fa(5 * 60)
        self.stato = "idle"
        self.trascrivi(FINE)

        def gancio(o):
            if o.dormito == 20:
                self.nota(fa_s=0, nome="PROVA-A")
        self.ora.gancio = gancio
        self.assertEqual(self.lancia("PROVA-A", TTY, "/tmp/x", "--prova", "--attendi", "3"), 0)
        self.assertIn("FRENO SALTATO PROVA-A", self.log())

    def test_82_tetto_spento(self):
        self.riavviato_fa(15 * 60)
        self.riavviato_fa(5 * 60)
        self.pronta(nota_fa_s=60)
        self.r.FRENO_TETTO = 2  # <= FRENO_N: eccezione spenta, freno come prima
        self.assertIsNotNone(self.r.g_freno("PROVA-A"))


if __name__ == "__main__":
    unittest.main()
