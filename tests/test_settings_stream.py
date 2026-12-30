"""Check real HTTP chunks from the installed wheel, including the gzip stream."""

import os
import socket
import subprocess
import threading
from pathlib import Path
from secrets import token_urlsafe
from wsgiref.simple_server import make_server

import django
import pytest
import requests
import uvicorn
from django.conf import settings
from django.core.asgi import get_asgi_application
from django.core.management import call_command
from django.core.wsgi import get_wsgi_application
from django.template import Library
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.cache import set_response_etag
from django.views.decorators.csrf import csrf_protect

from django_template_streaming import UIGZipMiddleware, render_deferred_template, stream_ui_response

register = Library()


@register.simple_tag(takes_context=True)
def book_rows(context):
    return render_deferred_template(context, "rows.html", defer_key="defer_rows", values={"books": context["books"]})


class BooksMiddleware(UIGZipMiddleware):
    def process_template_response(self, request, response):
        if response.template_name == "books.html":
            stream_ui_response(request, response, defer_key="defer_rows", template_path=Path(__file__).parent / "templates" / "books.html")
        if "late" in request.GET:
            response.add_post_render_callback(set_response_etag)
        return response


@csrf_protect
def books(request):
    from catalog.models import Book

    rows = Book.objects.filter(author="Jane Austen").order_by("title")
    response = TemplateResponse(request, "books.html", {"books": rows})
    if "early" in request.GET:
        response.add_post_render_callback(set_response_etag)
    return response


urlpatterns = [path("books/", books)]


@pytest.fixture(scope="module", autouse=True)
def project(tmp_path_factory):
    settings.configure(
        ROOT_URLCONF=__name__,
        SECRET_KEY=token_urlsafe(),
        ALLOWED_HOSTS=["127.0.0.1"],
        INSTALLED_APPS=["catalog"],
        MIDDLEWARE=["django.middleware.common.CommonMiddleware", f"{__name__}.BooksMiddleware"],
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": tmp_path_factory.mktemp("db") / "db.sqlite3"}},
        TEMPLATES=[
            {
                "BACKEND": "django.template.backends.django.DjangoTemplates",
                "DIRS": [Path(__file__).parent / "templates"],
                "OPTIONS": {"builtins": [__name__], "context_processors": ["django.template.context_processors.request"]},
            }
        ],
    )
    django.setup()
    call_command("migrate", run_syncdb=True, interactive=False, verbosity=0)
    from catalog.models import load_books

    load_books()


@pytest.fixture(scope="module")
def server():
    host = "127.0.0.1"
    # Bind before starting the server to avoid a port-selection race.
    with socket.socket() as listener:
        listener.bind((host, 0))
        listener.listen()
        app = uvicorn.Server(uvicorn.Config(get_asgi_application(), lifespan="off"))
        thread = threading.Thread(target=app.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            yield f"http://{host}:{listener.getsockname()[1]}/books/"
        finally:
            app.should_exit = True
            thread.join()


@pytest.fixture(scope="module")
def buffered():
    with make_server("127.0.0.1", 0, get_wsgi_application()) as httpd:
        thread = threading.Thread(target=httpd.serve_forever)
        thread.start()
        try:
            response = requests.get(f"http://127.0.0.1:{httpd.server_port}/books/", timeout=15)
            assert response.status_code == 200
            assert "Transfer-Encoding" not in response.headers
            assert response.text.count("<li>") == 4 and "<li>Pride and Prejudice</li>" in response.text
            yield response.content
        finally:
            httpd.shutdown()
            thread.join()


@pytest.mark.parametrize("encoding", ["identity", "gzip", "gzip;q=0"])
def test_template_stream(server, buffered, encoding, tmp_path):
    with requests.get(server, headers={"Accept-Encoding": encoding}, stream=True, timeout=15) as response:
        assert response.status_code == 200
        assert response.headers["Transfer-Encoding"] == "chunked"
        assert "Accept-Encoding" in response.headers["Vary"]
        assert "Content-Length" not in response.headers
        assert response.headers.get("Content-Encoding") == ("gzip" if encoding == "gzip" else None)
        chunks = list(response.iter_content(None))
        assert b"".join(chunks) == buffered
        assert len(chunks) == 3
        assert chunks[0].endswith(b"<ul>") and chunks[1].count(b"<li>") == 4 and chunks[2].startswith(b"</ul>")
    if encoding == "gzip" and (out := os.getenv("SCREENSHOT_DIR")):
        subprocess.run(["bash", Path(__file__).with_name("screenshots.sh"), server, Path(out).resolve()], cwd=tmp_path, check=True)


def test_csrf_cookie(server):
    response = requests.get(f"{server}?form", timeout=15)
    assert response.status_code == 200
    assert response.headers["Transfer-Encoding"] == "chunked"
    assert response.cookies["csrftoken"] and 'name="csrfmiddlewaretoken"' in response.text


@pytest.mark.parametrize("callback", ["early", "late"])
def test_content_callbacks_keep_complete_document(server, buffered, callback):
    response = requests.get(f"{server}?{callback}", timeout=15)
    assert response.status_code == 200 and response.content == buffered
    assert "Transfer-Encoding" not in response.headers and response.headers["ETag"]


def test_range_and_repeated_block(server, buffered):
    response = requests.get(server, headers={"Range": "bytes=0-"}, timeout=15)
    assert "Content-Encoding" not in response.headers and "Transfer-Encoding" not in response.headers
    assert response.content == buffered
    repeated = requests.get(f"{server}?repeat", timeout=15)
    assert "Transfer-Encoding" not in repeated.headers
    assert repeated.text.count("<li>") == 8 and "render-" not in repeated.text
    assert repeated.headers["Content-Encoding"] == "gzip"
    plain = requests.get(f"{server}?repeat", headers={"Accept-Encoding": "br, gzip;q=0"}, timeout=15)
    assert "Content-Encoding" not in plain.headers
    assert "Accept-Encoding" in plain.headers["Vary"]
    assert plain.content == repeated.content
