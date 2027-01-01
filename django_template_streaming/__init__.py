"""### `defer_key`

Choose one context key for the [view and template tag](tests/test_settings_stream.py).
In the [page template](tests/templates/books.html), call the tag once where the [deferred fragment](tests/templates/rows.html) belongs.

`stream_ui_response` puts a function under that key for the current response.
`render_deferred_template` uses it to register the fragment. The browser receives
the opening HTML, the fragment and the closing HTML in one request.
"""

from gzip import GzipFile
from inspect import getclosurevars, isfunction
from pathlib import Path
from secrets import randbelow, token_hex

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.handlers.asgi import ASGIRequest
from django.http import StreamingHttpResponse
from django.http.request import MediaType
from django.middleware.csrf import CsrfViewMiddleware
from django.middleware.gzip import GZipMiddleware
from django.template.response import TemplateResponse
from django.utils.cache import patch_vary_headers
from django.utils.text import StreamingBuffer


def _csrf_callback(callback, request):
    if not isfunction(callback) or callback.__module__ != "django.utils.decorators":
        return False
    values = getclosurevars(callback).nonlocals
    return type(values.get("middleware")) is CsrfViewMiddleware and values.get("request") is request


def render_deferred_template(context, template_name, *, defer_key, values, prepare_key=None):
    """Call from a custom template tag at the point where the slower section belongs. Use the same `defer_key` as
    `stream_ui_response`.

    The tag keeps the current template variables for later rendering. Supply a function as `values` to fetch the
    section's
    data only when it renders. If streaming is unavailable, the tag renders it immediately.

    For example, count the books by language after sending the catalog heading.

    ```python
    from django.db.models import Count


    @register.simple_tag(takes_context=True)
    def language_totals(context):
        rows = context["rows"]
        return render_deferred_template(
            context,
            "totals.html",
            defer_key="defer_rows",
            values=lambda: {"totals": list(rows.order_by().values("language").annotate(count=Count("pk")))},
        )
    ```
    """
    template = context.template.engine.get_template(template_name)
    prepare = context.get(prepare_key) if prepare_key else None
    defer = context.get(defer_key)

    def render():
        if prepare:
            prepare()
        with target.push(values() if callable(values) else values):
            return template.render(target)

    if not defer:
        target = context
        return render()
    # The outer template may pop loop and block variables before the deferred
    # renderer runs. Nested includes must not register another deferred block.
    captured = context.flatten()
    captured.pop(defer_key, None)
    if prepare_key:
        captured.pop(prepare_key, None)
    target = context.new(captured)
    return defer(render)


def stream_ui_response(
    request, response, *, defer_key, on_stream=None, template_path=None, template_dirs=None, middleware_chains=None, installed_apps=None
):
    """Call in a view before returning an unrendered `TemplateResponse` to display the start of a page sooner.

    For eligible ASGI requests with `DEBUG=False`, the function adds `defer_key` to the response context.
    When Django renders the page, the browser receives the opening HTML before the section marked by
    `render_deferred_template`.
    Set cookies and headers before this section runs.

    - `on_stream` receives the streaming response. Use it to record which requests streamed.
    - `template_path`, `template_dirs`, `middleware_chains` and `installed_apps` restrict streaming to tested
      configurations. This is useful when one installation overrides a shared template.
    """
    if (
        not isinstance(request, ASGIRequest)
        or request.method != "GET"
        or request.headers.get("Range")
        or type(response) is not TemplateResponse
        or response.status_code != 200
        or response.is_rendered
        # The opt-in admin timing wraps render() to measure the complete page.
        or "render" in vars(response)
        or settings.DEBUG
        or response.context_data is None
    ):
        return response

    # An override may set cookies or transform HTML during rendering, after
    # headers would have been sent. Only opt in the checked configuration.
    if middleware_chains is not None and tuple(settings.MIDDLEWARE) not in middleware_chains:
        return response
    if installed_apps is not None and tuple(settings.INSTALLED_APPS) != tuple(installed_apps):
        return response
    if template_dirs is not None and (
        len(settings.TEMPLATES) != 1
        or set(settings.TEMPLATES[0].get("OPTIONS", ())) - {"context_processors"}
        or any(Path(directory) not in template_dirs for directory in settings.TEMPLATES[0].get("DIRS", ()))
    ):
        return response
    if template_path is not None:
        template = response.resolve_template(response.template_name)
        if Path(template.origin.name) != Path(template_path):
            return response

    # Admin's native csrf_protect callback only sets headers and cookies. It
    # can run on the shell, but other callbacks may need the complete HTML.
    callbacks = list(response._post_render_callbacks)
    if not all(_csrf_callback(callback, request) for callback in callbacks):
        return response

    marker = f"render-{token_hex(16)}"
    renderers = []

    def defer(renderer):
        renderers.append(renderer)
        return marker

    # Template conditions may check whether a deferred block is available.
    # Only the corresponding template tag should invoke its renderer.
    defer.do_not_call_in_templates = True

    def after_render(rendered):
        rendered.context_data.pop(defer_key, None)
        if not renderers:
            return rendered
        boundary = marker.encode(rendered.charset)
        # Outer middleware can register a callback after this one. Give it a
        # complete buffered document, just as if the remaining content had rendered inline.
        if len(renderers) != 1 or rendered.content.count(boundary) != 1:
            rendered.content = rendered.rendered_content
            return rendered

        prefix, _, suffix = rendered.content.partition(boundary)
        render_remaining = renderers.pop()
        charset = rendered.charset
        if rendered._post_render_callbacks != [*callbacks, after_render]:
            # Complete the already-rendered document in place. Re-rendering its
            # prefix could discard per-request icon definitions emitted there.
            rendered.content = prefix + render_remaining().encode(charset) + suffix
            return rendered

        async def body():
            yield prefix
            remaining = (await sync_to_async(render_remaining, thread_sensitive=True)()).encode(charset)
            # Compression now runs off the event loop. Splitting this already
            # buffered HTML would add a thread handoff and gzip flush per 64 KB,
            # amplifying GIL contention under concurrent renders. ASGIHandler
            # still bounds network writes after compression (or without gzip).
            yield remaining
            yield suffix

        streamed = StreamingHttpResponse(
            body(),
            status=rendered.status_code,
            reason=rendered.reason_phrase,
            charset=rendered.charset,
            headers=rendered.headers,
        )
        streamed.headers.pop("Content-Length", None)
        streamed.cookies = rendered.cookies
        streamed.context_data = rendered.context_data
        streamed._resource_closers.extend(rendered._resource_closers)
        if on_stream is not None:
            on_stream(streamed)
        return streamed

    response.context_data[defer_key] = defer
    response.add_post_render_callback(after_render)
    return response


async def _compress_async_ui(sequence, max_random_bytes):
    buffer = StreamingBuffer()
    filename = "a" * randbelow(max_random_bytes) if max_random_bytes else None
    compressor = GzipFile(filename=filename, mode="wb", compresslevel=6, fileobj=buffer, mtime=0)

    def compress(chunk):
        compressor.write(chunk)
        compressor.flush()
        return buffer.read()

    try:
        yield buffer.read()
        async for chunk in sequence:
            # zlib releases the GIL, but a synchronous call still blocks the
            # ASGI loop until it can acquire it again. Under concurrent renders
            # that stalls unrelated requests and holds their admission slots.
            yield await sync_to_async(compress, thread_sensitive=True)(chunk)
    finally:
        # Use the same executor so cancellation cannot close the compressor
        # while an outstanding write is still running in that thread.
        await sync_to_async(compressor.close, thread_sensitive=True)()
    yield buffer.read()


class UIGZipMiddleware(GZipMiddleware):
    """Add this class to `MIDDLEWARE` to send compressed page sections as they become available.

    When a browser accepts gzip, Django compresses each chunk of an asynchronous response and updates the
    response headers.
    The browser can display the first chunk while the server prepares the next one.
    """

    def process_response(self, request, response):
        if request.method not in {"GET", "HEAD"} or request.headers.get("Range") or response.status_code != 200:
            return response
        if response.has_header("Content-Encoding"):
            return response
        # Django's gzip check also matches gzip;q=0, which opts out.
        patch_vary_headers(response, ("Accept-Encoding",))
        encodings = map(MediaType, request.headers.get("Accept-Encoding", "").split(","))
        if not any(encoding.main_type == "gzip" and not encoding.sub_type and encoding.quality > 0 for encoding in encodings):
            return response
        if not isinstance(response, StreamingHttpResponse) or not response.is_async:
            return super().process_response(request, response)
        response.streaming_content = _compress_async_ui(response.streaming_content, self.max_random_bytes)
        response.headers.pop("Content-Length", None)
        if (etag := response.get("ETag")) and etag.startswith('"'):
            response["ETag"] = "W/" + etag
        response["Content-Encoding"] = "gzip"
        return response
