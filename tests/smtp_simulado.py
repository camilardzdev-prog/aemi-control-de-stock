"""Servidor SMTP de mentira en 127.0.0.1: habla el protocolo por un socket real y puede
rechazar destinatarios o cortar la conexión en el momento que pida la prueba. No reenvía nada."""

from __future__ import annotations

import socketserver
import threading


class ServidorSMTP:
    """``corte``: None | "antes_de_data" | "durante_data" | "tras_data" | "rechaza_data" | "quit"."""

    def __init__(self, *, corte=None, rechazados=()):
        self.corte = corte
        self.rechazados = set(rechazados)
        self.recibidos: list[list[str]] = []  # destinatarios de cada mensaje que sí tiene
        self.conexiones = 0
        servidor = self

        class Sesion(socketserver.StreamRequestHandler):
            def _decir(self, texto):
                self.wfile.write(texto.encode() + b"\r\n")

            def handle(self):
                servidor.conexiones += 1
                para = []
                self._decir("220 simulado")
                while linea := self.rfile.readline():
                    orden = linea.decode().strip()
                    verbo = orden.split(" ")[0].split(":")[0].upper()
                    if verbo in ("EHLO", "HELO", "MAIL", "RSET"):
                        self._decir("250 ok")
                    elif verbo == "RCPT":
                        email = orden.split("<")[1].split(">")[0].lower()
                        if email in servidor.rechazados:
                            self._decir("550 5.1.1 no existe")
                        elif servidor.corte == "antes_de_data":
                            return
                        else:
                            para.append(email)
                            self._decir("250 ok")
                    elif verbo == "DATA":
                        if servidor.corte == "durante_data":
                            return
                        self._decir("354 adelante")
                        while self.rfile.readline() not in (b".\r\n", b""):
                            pass
                        if servidor.corte == "rechaza_data":
                            self._decir("554 5.7.1 rechazado por contenido")
                            continue
                        servidor.recibidos.append(sorted(para))
                        if servidor.corte == "tras_data":  # lo aceptó y se cortó antes de avisar
                            return
                        self._decir("250 en cola")
                    elif verbo == "QUIT":
                        self._decir(
                            "451 error al cerrar" if servidor.corte == "quit" else "221 adiós"
                        )
                        return

        self._tcp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Sesion)
        self._tcp.daemon_threads = True
        self.puerto = self._tcp.server_address[1]
        threading.Thread(target=self._tcp.serve_forever, args=(0.05,), daemon=True).start()

    def configurar(self, app):
        app.config.update(
            MAIL_MODO="smtp",
            MAIL_PERMITIR_ENVIO_REAL=True,  # "real" = este socket local
            MAIL_SMTP_HOST="127.0.0.1",
            MAIL_SMTP_PORT=self.puerto,
            MAIL_SMTP_SEGURIDAD="ninguna",
            MAIL_SMTP_USUARIO="",
            MAIL_SMTP_PASSWORD="",
            MAIL_SMTP_TIMEOUT=5,
            MAIL_REMITENTE="avisos@example.com",
        )

    def cerrar(self):
        self._tcp.shutdown()
        self._tcp.server_close()
