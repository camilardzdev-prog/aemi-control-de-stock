from flask import Response, g, redirect, render_template, request, url_for

from app.pages import bp


def _destino_seguro(valor: str | None) -> str:
    """Solo rutas internas ("/algo"); evita redirecciones abiertas a otros sitios."""
    if valor and valor.startswith("/") and not valor.startswith("//") and "\\" not in valor:
        return valor
    return url_for("pages.inicio")


@bp.get("/robots.txt")
def robots():
    return Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")


@bp.get("/login")
def login():
    if g.get("usuario_id") is not None:
        return redirect(_destino_seguro(request.args.get("siguiente")))
    return render_template("login.html", siguiente=_destino_seguro(request.args.get("siguiente")))


@bp.get("/")
def inicio():
    # Etapa 4: panel mínimo con sesión. El dashboard completo llega en la Etapa 10.
    from flask_login import current_user

    return render_template("inicio.html", usuario=current_user)
