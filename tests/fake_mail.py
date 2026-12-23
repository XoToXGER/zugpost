"""Kleiner IMAP- und SMTP-Server mit freigegebenen Postfächern, wie Microsoft 365, Exchange im Haus oder Dovecot sie anbieten."""
import base64, re, socketserver, threading


class Box:
    def __init__(self, *names):
        self.f = {n: {} for n in names}; self.n = 0

    def add(self, name, raw, flags=""):
        self.n += 1; self.f[name][self.n] = [raw, set(flags.split())]; return self.n


class Server:
    """mode: 365 (Token, Benutzername = Postfach) | exchange (name\\alias) | ordner (NAMESPACE)"""
    def __init__(self, mode):
        self.mode, self.boxes, self.rights, self.log, self.sent, self.sendas, self.smtp_off = mode, {}, set(), [], [], True, False; me = self

        class Imap(socketserver.StreamRequestHandler):
            def out(self, s):
                self.wfile.write((s if isinstance(s, bytes) else s.encode()) + b"\r\n")

            def handle(self):
                self.out("* OK " + ("The Microsoft Exchange IMAP4 service is ready." if me.mode != "ordner" else "Dovecot ready.")); box = cur = None
                for line in self.rfile:
                    line = line.rstrip(b"\r\n"); lit = b""
                    if m := re.search(rb"\{(\d+)\}$", line):
                        self.out("+ weiter"); lit = self.rfile.read(int(m[1])); self.rfile.readline()
                    l = line.decode(); tag, _, rest = l.partition(" "); cmd, _, arg = rest.partition(" "); cmd = cmd.upper(); A = [re.sub(r"\\(.)", r"\1", a[1:-1]) if a.startswith('"') else a for a in re.findall(r'"(?:\\.|[^"\\])*"|\([^)]*\)|\S+', arg)]; good = lambda t="fertig": self.out(f"{tag} OK {t}")
                    if cmd == "CAPABILITY":
                        self.out("* CAPABILITY IMAP4rev1 UIDPLUS MOVE AUTH=XOAUTH2" + (" NAMESPACE" if me.mode == "ordner" else "")); good()
                    elif cmd in ("LOGIN", "AUTHENTICATE"):
                        if cmd == "LOGIN":
                            u, ok = A[0], A[1] == "geheim"; name = u.split("\\")[0]; target = next((b for b in me.boxes if b.split("@")[0] == u.split("\\")[1]), "?") if "\\" in u else u
                        else:
                            self.out("+ "); t = base64.b64decode(self.rfile.readline()).decode(); target = re.search("user=(.*?)\x01", t)[1]; name = re.search("Bearer (.*?)\x01", t)[1].split(":")[-1]; ok = "Bearer tok:" in t
                        me.log.append((name, target))
                        if ok and target in me.boxes and (name == target or (name, target) in me.rights):
                            box = me.boxes[target]; good()
                        else:
                            self.out(f"{tag} NO AUTHENTICATE failed.")
                    elif cmd == "LOGOUT":
                        self.out("* BYE"); good(); return
                    elif cmd == "NAMESPACE":
                        self.out('* NAMESPACE (("" "/")) (("Andere/" "/")) NIL'); good()
                    elif cmd == "LIST":
                        p = re.compile(re.escape(A[1]).replace(r"\*", ".*") + "$")
                        for n in box.f:
                            p.match(n) and self.out(f'* LIST ({chr(92) + "Noselect" if n in ("Andere", "Andere/vertrieb") else ""}) "/" "{n}"')
                        good()
                    elif cmd in ("SELECT", "EXAMINE"):
                        if A[0] not in box.f:
                            self.out(f"{tag} NO gibt es nicht"); continue
                        cur = box.f[A[0]]; self.out(f"* {len(cur)} EXISTS"); self.out("* OK [UIDVALIDITY 7] ok"); good()
                    elif cmd == "APPEND":
                        n = box.add(A[0], lit, re.search(r"\((.*?)\)", arg)[1]); good(f"[APPENDUID 7 {n}] ok")
                    elif cmd == "CREATE":
                        me.log.append(("create", A[0])); box.f.setdefault(A[0], {}); good()
                    elif cmd == "UID":
                        us = [int(x) for x in A[1].split(",")] if A[1][0].isdigit() else []
                        if A[0] == "SEARCH":
                            self.out("* SEARCH " + " ".join(map(str, cur)))
                        elif A[0] == "FETCH":
                            for u in us:
                                r, f = cur[u]; h = f"* {u} FETCH (UID {u} FLAGS ({' '.join(sorted(f))})"
                                self.out(h + ")") if "BODY" not in arg else self.out(f'{h} INTERNALDATE "23-Dec-2026 10:00:00 +0100" BODY[] {{{len(r)}}}\r\n'.encode() + r + b")")
                        elif A[0] == "STORE":
                            [cur[u][1].add(re.search(r"\((.*?)\)", arg)[1]) for u in us]
                        elif A[0] == "MOVE":
                            for u in us:
                                r, f = cur.pop(u); n = box.add(A[2], r, " ".join(f)); self.out(f"* OK [COPYUID 7 {u} {n}] ok")
                        elif A[0] == "EXPUNGE":
                            [cur.pop(u) for u in us]
                        good()
                    else:
                        good()

        class Smtp(socketserver.StreamRequestHandler):
            def handle(self):
                w = lambda s: self.wfile.write(s.encode() + b"\r\n"); w("220 da"); who = frm = None
                for line in self.rfile:
                    l = line.decode().strip(); u = l.upper()
                    if u.startswith("EHLO"):
                        w("250-da"); w("250 AUTH XOAUTH2 PLAIN")
                    elif u.startswith("AUTH"):
                        t = base64.b64decode(l.split()[2]).decode()
                        if me.smtp_off:
                            w("535 5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled for the Mailbox."); continue
                        who = re.search("user=(.*?)\x01", t)[1] if "XOAUTH2" in u else t.split("\0")[1]; w("235 ok")
                    elif u.startswith("MAIL"):
                        frm = re.search("<(.*?)>", l)[1]; w("250 ok")
                    elif u.startswith("DATA"):
                        w("354 los"); d = b""
                        while (x := self.rfile.readline()) != b".\r\n":
                            d += x
                        if frm != who and not me.sendas:
                            w("554 5.2.252 SendAsDenied; not allowed to send as this address"); continue
                        me.sent.append((who, frm, d)); w("250 ok")
                    elif u.startswith("QUIT"):
                        w("221 tschüss"); return
                    else:
                        w("250 ok")
        T = type("T", (socketserver.ThreadingTCPServer,), dict(allow_reuse_address=True, daemon_threads=True)); self.s = [T(("127.0.0.1", 0), h) for h in (Imap, Smtp)]; self.ports = [x.server_address[1] for x in self.s]; [threading.Thread(target=x.serve_forever, daemon=True).start() for x in self.s]

    def stop(self):
        [(x.shutdown(), x.server_close()) for x in self.s]
