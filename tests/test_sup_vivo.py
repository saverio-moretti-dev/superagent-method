"""Tests for tools/sup-vivo.py. Run: cd tests && python3 -m unittest test_sup_vivo"""
import importlib.util, json, os, shutil, tempfile, time, unittest

QUI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sup_vivo", os.path.join(QUI, "..", "tools", "sup-vivo.py"))
sv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sv)

T = 1_800_000_000.0


def stato(**k):
    s = {"vivo": False, "riavvio": None, "blocco": None, "sup2": None, "passaggio": None, "rete": True,
         "spento": False, "assenze": 0, "riaperture": [], "riaperto_t": None, "adesso": T}
    s.update(k)
    return s


class Decidi(unittest.TestCase):
    def test_vivo(self):
        self.assertEqual(sv.decidi(stato(vivo=True, assenze=2))[::2], ("nulla", 0))

    def test_sconosciuto_non_decide(self):
        self.assertEqual(sv.decidi(stato(vivo=None, assenze=2))[0], "aspetta")

    def test_spento_vince_su_tutto(self):
        self.assertEqual(sv.decidi(stato(spento=True, assenze=9))[0], "aspetta")

    def test_conta_assenze_poi_riapre(self):
        a = 0
        for atteso in ("aspetta", "aspetta", "riapri"):
            az, _, a = sv.decidi(stato(assenze=a))
            self.assertEqual(az, atteso)
        self.assertEqual(a, 0)

    def test_attese_r33_azzerano(self):
        for k, v in (("riavvio", "riavvio in corso"), ("blocco", "blocco"), ("sup2", "SUP-2"), ("passaggio", "nota")):
            az, mot, a = sv.decidi(stato(assenze=5, **{k: v}))
            self.assertEqual((az, a), ("aspetta", 0), k)
            self.assertEqual(mot, v)

    def test_rete_assente_aspetta_e_tiene_il_conto(self):
        self.assertEqual(sv.decidi(stato(rete=False, assenze=2))[::2], ("aspetta", 2))
        self.assertEqual(sv.decidi(stato(rete=True, assenze=2))[0], "riapri")

    def test_in_verifica_non_riapre(self):
        self.assertEqual(sv.decidi(stato(assenze=5, riaperto_t=T - 60))[0], "aspetta")
        self.assertEqual(sv.decidi(stato(assenze=5, riaperto_t=T - 200))[0], "riapri")

    def test_freno_alla_terza(self):
        self.assertEqual(sv.decidi(stato(assenze=2, riaperture=[T - 600]))[0], "riapri")
        self.assertEqual(sv.decidi(stato(assenze=2, riaperture=[T - 600, T - 300]))[0], "freno")
        self.assertEqual(sv.decidi(stato(assenze=2, riaperture=[T - 4000, T - 300]))[0], "riapri")


class Lettori(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_riavvio_da_ps(self):
        ps = ("101 /opt/homebrew/bin/python3 /x/tools/riavvia.py --sup --attendi 3 /dev/ttys001\n"
              "102 /bin/zsh -c python3 /x/riavvia.py PROVA ttys002\n")
        self.assertIn("101", sv.g_riavvio("SUPERAGENTE", ps))
        self.assertIsNone(sv.g_riavvio("SUPERAGENTE", ps.splitlines()[1]))
        self.assertIsNotNone(sv.g_riavvio("PROVA", "7 python3 /x/riavvia.py PROVA ttys002"))
        self.assertIsNone(sv.g_riavvio("PROVA", "7 python3 /x/riavvia.py ALTRO ttys002"))

    def test_blocco(self):
        with open(os.path.join(self.d, "ttys004.json"), "w") as f:
            json.dump({"t": T - 100, "nome": "PROVA-2"}, f)
        self.assertIsNotNone(sv.g_blocco("PROVA", self.d, adesso=T))
        self.assertIsNone(sv.g_blocco("PROVA", self.d, adesso=T + 400))
        self.assertIsNone(sv.g_blocco("ALTRO", self.d, adesso=T))

    def test_passaggio_e_sup2(self):
        n = os.path.join(self.d, "PROVA.md")
        open(n, "w").close()
        self.assertIsNotNone(sv.g_passaggio("PROVA", self.d))
        os.utime(n, (time.time() - 3600,) * 2)
        self.assertIsNone(sv.g_passaggio("PROVA", self.d))
        open(os.path.join(self.d, "PROVA.pronto"), "w").close()
        self.assertIsNotNone(sv.g_passaggio("PROVA", self.d))
        s2 = os.path.join(self.d, "sup2.json")
        self.assertIsNone(sv.g_sup2(s2))
        open(s2, "w").close()
        self.assertIsNotNone(sv.g_sup2(s2))

    def test_rete_forzata(self):
        ko = os.path.join(self.d, "ko")
        open(ko, "w").close()
        self.assertFalse(sv.rete_ok("https://example.invalid", ko))

    def test_command(self):
        p = os.path.join(self.d, "a.command")
        dentro = sv.scrivi_command(p, "/a b/c", "PROVA-SUPVIVO", "claude")
        self.assertIn("-n PROVA-SUPVIVO --remote-control PROVA-SUPVIVO", dentro)
        self.assertIn("'/riparti prova-supvivo'", dentro)
        self.assertTrue(os.access(p, os.X_OK))


class Giro(unittest.TestCase):
    """Whole tick with a fake `claude agents` and --secco (nothing opened)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.agenti = os.path.join(self.d, "agenti.json")
        self.fc = os.path.join(self.d, "claude")
        with open(self.fc, "w") as f:
            f.write(f"#!/bin/sh\ncat {self.agenti}\n")
        os.chmod(self.fc, 0o755)
        os.makedirs(os.path.join(self.d, "pass"))
        self.a = sv.argomenti(["--nome", "PROVA-SUPVIVO", "--cartella", self.d, "--claude", self.fc,
                               "--passaggi", os.path.join(self.d, "pass"), "--blocchi", os.path.join(self.d, "bl"),
                               "--sup2", os.path.join(self.d, "sup2.json"), "--stato-dir", os.path.join(self.d, "st"),
                               "--log", os.path.join(self.d, "log"), "--url", "http://127.0.0.1:9",
                               "--secco"])

    def tearDown(self):
        shutil.rmtree(self.d)

    def metti(self, nomi):
        with open(self.agenti, "w") as f:
            json.dump([{"pid": 1, "name": n, "kind": "interactive"} for n in nomi], f)

    def test_assente_rete_chiusa_aspetta(self):
        # 127.0.0.1:9 refuses: network "absent" → waits, never reopens
        self.metti(["ALTRO"])
        for _ in range(4):
            self.assertEqual(sv.giro(self.a)[0], "aspetta")

    def test_ciclo_riapre_verifica(self):
        self.a.url = "https://api.anthropic.com"
        if not sv.rete_ok(self.a.url):
            self.skipTest("rete assente")
        self.metti(["ALTRO"])
        self.assertEqual([sv.giro(self.a)[0] for _ in range(3)], ["aspetta", "aspetta", "riapri"])
        self.assertTrue(os.path.exists(os.path.join(self.d, "st", "apri-PROVA-SUPVIVO.command")))
        self.assertEqual(sv.giro(self.a)[0], "aspetta")  # in verifica
        self.metti(["PROVA-SUPVIVO-2"])
        self.assertEqual(sv.giro(self.a)[0], "nulla")
        with open(self.a.log) as f:
            log = f.read()
        self.assertIn("A SECCO", log)
        self.assertIn("RIAPERTO verificato", log)

    def test_fallito_dopo_verifica(self):
        self.a.url = "https://api.anthropic.com"
        if not sv.rete_ok(self.a.url):
            self.skipTest("rete assente")
        self.metti([])
        self.assertEqual([sv.giro(self.a)[0] for _ in range(3)], ["aspetta", "aspetta", "riapri"])
        memf = os.path.join(self.d, "st", "stato.json")
        with open(memf) as f:
            mem = json.load(f)
        mem["riaperto_t"] -= sv.VERIFICA_S + 1
        with open(memf, "w") as f:
            json.dump(mem, f)
        sv.giro(self.a)
        with open(self.a.log) as f:
            self.assertIn("FALLITO", f.read())


if __name__ == "__main__":
    unittest.main()
