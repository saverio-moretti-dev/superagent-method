#!/usr/bin/env python3
"""Test di tools/vivi.py (G1 B4): comando dentro il wrapper zsh, processo claude, id dei task dalle trascrizioni.

Lancio:  python3 -m unittest discover -s tests -v     (dalla radice di superagent-method)
"""
import importlib.util, json, os, shutil, tempfile, unittest

QUI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("vivi", os.path.join(QUI, "..", "tools", "vivi.py"))
vivi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vivi)

WRAP = ("/bin/zsh -c source /x/snapshot.sh 2>/dev/null || true && setopt NO_EXTENDED_GLOB 2>/dev/null || true && "
        "eval 'cd \"$HOME/hub\" && tail -n0 -F coda.jsonl | grep --line-buffered '\"'\"'\"sveglia\": true'\"'\"'' "
        "< /dev/null && pwd -P >| /tmp/claude-1-cwd")


class Vivi(unittest.TestCase):
    def test_comando_eval(self):
        self.assertEqual(vivi.comando_eval(WRAP),
                         "cd \"$HOME/hub\" && tail -n0 -F coda.jsonl | grep --line-buffered '\"sveglia\": true'")
        self.assertIsNone(vivi.comando_eval("/usr/bin/caffeinate -i"))

    def test_e_normale_lsp(self):
        # 23/11: sourcekit-lsp (swift-lsp) bloccava il riavvio di CONCORRENTI come «lavoro in sottofondo»
        self.assertTrue(vivi.e_normale("sourcekit-lsp"))
        self.assertTrue(vivi.e_normale("/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/sourcekit-lsp"))
        for n in ("clangd", "gopls", "rust-analyzer", "jdtls", "ruby-lsp", "lua-language-server", "lua-language-ser"):
            self.assertTrue(vivi.e_normale(n), n)
        self.assertFalse(vivi.e_normale("tail -n0 -F coda.jsonl"))
        self.assertFalse(vivi.e_normale("zsh"))
        self.assertFalse(vivi.e_normale("lua-language"))

    def test_git_interno(self):
        # 12/12 (SUP-2): il git interno di Claude Code (fsmonitor, ore di vita, rinasce) bloccava ogni riavvio di APP
        wrap = ('/bin/sh -c exec 3<&0; "$@" & watcher=$!; (read -r _ <&3; kill 0) & stopper=$!; wait $watcher; kill $stopper '
                'sh /opt/homebrew/bin/git -c protocol.ext.allow=never -c core.alternateRefsCommand=f() { git --git-dir="$1" '
                "for-each-ref --format='%(objectname)'; }; f -c submodule.recurse=false -c core.hooksPath=/dev/null "
                "-c core.fsmonitor= fsmonitor--daemon run")
        git = ("/opt/homebrew/bin/git -c protocol.ext.allow=never -c gc.auto=0 --literal-pathspecs -c core.hooksPath=/dev/null "
               "-c core.fsmonitor= fsmonitor--daemon run")
        self.assertTrue(vivi.e_git_interno(wrap))
        self.assertTrue(vivi.e_git_interno(git))
        # lavoro vero: Bash/Monitor in sottofondo (zsh eval), git dell'utente, sh qualunque
        self.assertFalse(vivi.e_git_interno(WRAP))
        self.assertFalse(vivi.e_git_interno("/bin/zsh -c eval 'git -c protocol.ext.allow=never fetch' < /dev/null"))
        self.assertFalse(vivi.e_git_interno("git fetch origin"))
        self.assertFalse(vivi.e_git_interno("/bin/sh -c sleep 900"))
        self.assertFalse(vivi.e_git_interno('/bin/sh -c exec 3<&0; "$@" & watcher=$!; wait $watcher sh sleep 900'))
        self.assertFalse(vivi.e_git_interno(""))

    def test_e_mcp(self):
        # 19/12: un server MCP compilato, figlio diretto di claude, bloccava il riavvio come «lavoro in sottofondo»
        conf = {"/opt/x/bin/ponte --porta 1", "/opt/x/avvia.sh"}
        self.assertTrue(vivi.e_mcp("/opt/x/release/AudioProMCP", set()))          # dal nome dell'eseguibile
        self.assertTrue(vivi.e_mcp("/opt/x/bin/ponte --porta 1", conf))           # dalla configurazione
        self.assertTrue(vivi.e_mcp("/bin/bash /opt/x/avvia.sh", conf))            # server che è uno script di shell
        # lavoro vero: continua a bloccare, anche se nomina un server
        self.assertFalse(vivi.e_mcp(WRAP, conf))
        self.assertFalse(vivi.e_mcp("/bin/zsh -c eval '/opt/x/release/AudioProMCP' < /dev/null", conf))
        self.assertFalse(vivi.e_mcp("tail -F /opt/x/mcp.log", conf))
        self.assertFalse(vivi.e_mcp("tail -F /opt/x/avvia.sh", conf))
        self.assertFalse(vivi.e_mcp("/opt/x/bin/ponte --altro", conf))
        self.assertFalse(vivi.e_mcp("/bin/sh -c sleep 900", conf))
        self.assertFalse(vivi.e_mcp("", conf))

    def test_server_mcp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        casa, vivi.CASA = vivi.CASA, d
        self.addCleanup(setattr, vivi, "CASA", casa)
        self.assertEqual(vivi.server_mcp(), set())                                # niente file: nessun server, nessun errore
        prog = os.path.join(d, "prog")
        os.mkdir(prog)
        with open(os.path.join(d, ".claude.json"), "w") as h:
            json.dump({"mcpServers": {"a": {"command": "/b/a", "args": ["-x"]}, "web": {"type": "http", "url": "u"}},
                       "projects": {prog: {"mcpServers": {"b": {"command": "/b/b"}}}, "/non/esiste": {}}}, h)
        with open(os.path.join(prog, ".mcp.json"), "w") as h:
            json.dump({"mcpServers": {"c": {"command": "/b/c", "args": ["1", "2"]}}}, h)
        self.assertEqual(vivi.server_mcp(), {"/b/a -x", "/b/b", "/b/c 1 2"})

    def test_figli_veri(self):
        # processi veri: il server si ignora, un lavoro della shell si vede ancora
        import subprocess
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        server = os.path.join(d, "AudioProMCP")
        os.symlink("/bin/sleep", server)
        p1 = subprocess.Popen([server, "30"])
        p2 = subprocess.Popen(["/bin/zsh", "-c", "eval 'sleep 30' < /dev/null && pwd -P >| /dev/null"])
        for p in (p1, p2):
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        spec2 = importlib.util.spec_from_file_location("riavvia_figli", os.path.join(QUI, "..", "tools", "riavvia.py"))
        import sys
        sys.path.insert(0, os.path.join(QUI, "..", "tools"))
        r = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(r)
        lavori = " | ".join(r.figli_lavoro(os.getpid()))
        self.assertIn(str(p2.pid), lavori)
        self.assertNotIn(str(p1.pid), lavori)
        pid = [p for p, _ in vivi.figli(os.getpid())]
        self.assertIn(p2.pid, pid)
        self.assertNotIn(p1.pid, pid)

    def test_e_claude(self):
        self.assertTrue(vivi.e_claude("claude -n METODO"))
        self.assertTrue(vivi.e_claude("/Users/x/.local/share/claude/versions/2.1.319 --x"))
        self.assertTrue(vivi.e_claude("2.1.319"))
        self.assertFalse(vivi.e_claude("ugrep -G --line-buffered x"))
        self.assertFalse(vivi.e_claude("/bin/zsh -c x"))
        self.assertFalse(vivi.e_claude(""))

    def test_id_dei_task(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        f = os.path.join(d, "s.jsonl")
        voci = [
            {"message": {"content": [{"type": "tool_use", "id": "u1", "name": "Monitor",
                                      "input": {"command": "tail -F a", "description": "coda"}}]}},
            {"message": {"content": [{"type": "tool_result", "tool_use_id": "u1",
                                      "content": "Monitor started (task bAAA1, expires in 30m)"}]}},
            {"message": {"content": [{"type": "tool_use", "id": "u2", "name": "Bash",
                                      "input": {"command": "sleep 900", "run_in_background": True}}]}},
            {"message": {"content": [{"type": "tool_result", "tool_use_id": "u2",
                                      "content": [{"type": "text", "text": "Command running in background with ID: bBBB2. Output…"}]}]}},
            {"message": {"content": [{"type": "tool_use", "id": "u3", "name": "Bash", "input": {"command": "ls"}}]}},
            {"message": {"content": [{"type": "tool_use", "id": "u4", "name": "Monitor",
                                      "input": {"command": "tail -F a", "description": "coda"}}]}},
            {"message": {"content": [{"type": "tool_result", "tool_use_id": "u4",
                                      "content": "Monitor started (task bCCC3, expires in 30m)"}]}},
        ]
        with open(f, "w") as h:
            h.write("".join(json.dumps(v) + "\n" for v in voci))
        m = vivi.id_dei_task([f])
        self.assertEqual(m["tail -F a"], ("Monitor", "bCCC3", "coda"))   # riarmato: vale l'ultimo id
        self.assertEqual(m["sleep 900"], ("Bash", "bBBB2", ""))
        self.assertNotIn("ls", m)

    def test_testo(self):
        t = vivi.testo([{"pid": 1, "kind": "Monitor", "id": "bX", "description": "coda", "command": "tail -F a"},
                        {"pid": 2, "kind": "?", "id": None, "description": "", "command": "sleep 9"}])
        self.assertIn("Monitor bX «coda»: tail -F a", t)
        self.assertIn("background task (id unknown): sleep 9", t)


if __name__ == "__main__":
    unittest.main()
