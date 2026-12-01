"""Offline Chrome keyboard, dialog, and 320/375px viewport checks."""

import json
import os
import select
import subprocess
import tempfile
import time
from pathlib import Path

from browser_support import (
    ChromeDevTools,
    find_chrome,
    require_linux_network_isolation,
    serve_offline_frontend,
)
from browser_workspace_offline import FAKE, PUBLIC

if os.name != "nt":
    import fcntl


def main():
    require_linux_network_isolation()
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("Chrome unavailable")
    html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    html = html.replace("</body>", FAKE + "</body>")
    with tempfile.TemporaryDirectory(prefix="trendscout-cdp-") as directory:
        if os.name == "nt":
            browser = ChromeDevTools(chrome, Path(directory) / "profile")
            call = browser.call
        else:
            p2c_r, p2c_w = os.pipe()
            c2p_r, c2p_w = os.pipe()
            child_r = fcntl.fcntl(p2c_r, fcntl.F_DUPFD, 10)
            child_w = fcntl.fcntl(c2p_w, fcntl.F_DUPFD, 10)
            os.set_inheritable(child_r, True)
            os.set_inheritable(child_w, True)

            def child_setup():
                os.dup2(child_r, 3)
                os.dup2(child_w, 4)

            env = {
                key: value
                for key, value in os.environ.items()
                if key.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
            }
            command = [chrome, "--headless", "--no-sandbox", "--disable-gpu",
                "--disable-background-networking", "--disable-extensions", "--no-proxy-server",
                "--disable-sync", "--disable-component-update", "--allow-file-access-from-files",
                "--no-first-run", "--remote-debugging-pipe",
                "--user-data-dir=" + directory + "/profile", "about:blank"]
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=False,
                preexec_fn=child_setup, env=env)
            for fd in (p2c_r, c2p_w, child_r, child_w):
                os.close(fd)
            pending = b""
            counter = 0

            def call(method, params=None, session=None):
                nonlocal pending, counter
                counter += 1
                message = {"id": counter, "method": method, "params": params or {}}
                if session:
                    message["sessionId"] = session
                os.write(p2c_w, json.dumps(message).encode() + b"\0")
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    while b"\0" in pending:
                        raw, pending = pending.split(b"\0", 1)
                        if not raw:
                            continue
                        reply = json.loads(raw)
                        if reply.get("id") == counter:
                            if "error" in reply:
                                raise RuntimeError(str(reply["error"]))
                            return reply.get("result", {})
                    ready, _, _ = select.select([c2p_r], [], [], max(0, deadline - time.monotonic()))
                    if not ready:
                        break
                    chunk = os.read(c2p_r, 65536)
                    if not chunk:
                        break
                    pending += chunk
                raise RuntimeError("Chrome DevTools response timeout")

        frontend_server = serve_offline_frontend(PUBLIC, html)
        frontend_url = frontend_server.__enter__()
        try:
            target = call("Target.createTarget", {"url": "about:blank"})["targetId"]
            session = call("Target.attachToTarget", {"targetId": target, "flatten": True})[
                "sessionId"
            ]
            call("Page.enable", session=session)
            call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 375, "height": 820, "deviceScaleFactor": 1, "mobile": True},
                session,
            )
            call("Page.navigate", {"url": frontend_url}, session)

            def evaluate(expression):
                result = call(
                    "Runtime.evaluate", {"expression": expression, "returnByValue": True}, session
                )
                if "exceptionDetails" in result:
                    raise RuntimeError("evaluation failed: " + expression)
                return result["result"].get("value")

            def press(key, code, virtual_key, text=None, modifiers=0):
                for event in ("keyDown", "keyUp"):
                    params = {
                        "type": event,
                        "key": key,
                        "code": code,
                        "windowsVirtualKeyCode": virtual_key,
                        "nativeVirtualKeyCode": virtual_key,
                        "modifiers": modifiers,
                    }
                    if text is not None and event == "keyDown":
                        params["text"] = text
                    call("Input.dispatchKeyEvent", params, session)

            for _ in range(150):
                if evaluate(
                    "document.readyState==='complete' && !document.documentElement.classList.contains('js-pending')"
                ):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("dashboard module did not finish loading")
            if evaluate("visualViewport.width") != 375:
                raise RuntimeError("visual viewport is not 375px: " + str(evaluate("visualViewport.width")))
            if evaluate("document.documentElement.scrollWidth > innerWidth"):
                raise RuntimeError("375px page has horizontal overflow")
            if not evaluate("typeof window.releaseCapabilities === 'function'"):
                raise RuntimeError("offline capability fixture is not ready to release")
            evaluate("window.releaseCapabilities()")

            evaluate("document.querySelector('#menu-toggle').click()")
            if not evaluate("document.querySelector('#app-shell').classList.contains('menu-open')"):
                raise RuntimeError("mobile menu did not open")
            evaluate("document.querySelector('[data-nav=overview]').focus()")
            for event in ("keyDown", "keyUp"):
                call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": event,
                        "key": "Tab",
                        "code": "Tab",
                        "windowsVirtualKeyCode": 9,
                        "nativeVirtualKeyCode": 9,
                    },
                    session,
                )
            if evaluate("document.activeElement.dataset.nav") != "keywords":
                raise RuntimeError("Tab did not advance from Overview to Keywords")
            for event in ("keyDown", "keyUp"):
                call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": event,
                        "key": "Tab",
                        "code": "Tab",
                        "windowsVirtualKeyCode": 9,
                        "nativeVirtualKeyCode": 9,
                    },
                    session,
                )
            if evaluate("document.activeElement.dataset.nav") != "collections":
                raise RuntimeError("Tab did not advance from Keywords to Collections")
            for event in ("keyDown", "keyUp"):
                call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": event,
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                    session,
                )
            for _ in range(60):
                if evaluate("!document.querySelector('[data-view=collections]').hidden"):
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError("Enter did not navigate to Collections: " + str(evaluate("JSON.stringify({active:document.activeElement?.outerHTML,path:location.pathname,menu:document.querySelector('#app-shell')?.classList.contains('menu-open'),viewHidden:document.querySelector('[data-view=collections]')?.hidden})")))
            if evaluate("document.querySelector('#app-shell').classList.contains('menu-open')"):
                raise RuntimeError("navigation did not close the mobile menu")
            time.sleep(0.15)

            evaluate("document.querySelector('#collection-create').focus()")
            press(" ", "Space", 32, " ")
            if not evaluate("document.querySelector('#workbench-collection-dialog').open && document.activeElement.name==='name'"):
                raise RuntimeError("keyboard activation did not open the Collection form and focus its name field: " + str(evaluate("JSON.stringify({active:document.activeElement?.id,name:document.activeElement?.name,button:document.querySelector('#collection-create')?.outerHTML,dialog:document.querySelector('#workbench-collection-dialog')?.open,view:document.querySelector('[data-view=collections]')?.hidden})")))
            if not evaluate("document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]').id"):
                raise RuntimeError("Collection form dialog has no accessible title")
            call("Input.insertText", {"text": "Keyboard-created Collection"}, session)
            press("Tab", "Tab", 9)
            if evaluate("document.activeElement.name") != "description":
                raise RuntimeError("Collection form Tab order did not advance from name to description")
            press("Escape", "Escape", 27)
            if evaluate("document.querySelector('#workbench-collection-dialog').open || document.activeElement.id!=='collection-create'"):
                raise RuntimeError("Escape did not close the Collection form and restore focus")

            evaluate("document.querySelector('#collection-create').focus()")
            press(" ", "Space", 32, " ")
            if not evaluate("document.querySelector('#workbench-collection-dialog').open && document.activeElement.name==='name'"):
                raise RuntimeError("keyboard did not reopen the Collection form after focus restoration")
            call("Input.insertText", {"text": "Keyboard-created Collection"}, session)
            for _ in range(7):
                press("Tab", "Tab", 9)
            if not evaluate("document.activeElement.matches('#workbench-collection-dialog button[type=submit]')"):
                raise RuntimeError("Collection form keyboard sequence did not reach Save: " + str(evaluate("JSON.stringify({active:document.activeElement?.outerHTML,fields:[...document.querySelectorAll('#workbench-collection-dialog input,#workbench-collection-dialog textarea,#workbench-collection-dialog select,#workbench-collection-dialog button')].map(e=>({tag:e.tagName,name:e.name,type:e.type,text:e.textContent}))})")))
            press(" ", "Space", 32, " ")
            for _ in range(60):
                if evaluate("!document.querySelector('#workbench-collection-dialog').open"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("Enter did not submit the keyboard-created Collection")
            if not evaluate("window.testRequests.some(request=>request.path==='/api/v1/collections'&&request.method==='POST'&&JSON.parse(request.body).name==='Keyboard-created Collection')"):
                raise RuntimeError("keyboard-created Collection was not sent to the Collection API")
            if evaluate("document.activeElement.id") != "collection-create":
                raise RuntimeError("closing the Collection form did not restore focus to its opener")

            evaluate("document.querySelector('[data-collection-node] .workbench-context-button').click()")
            if not evaluate("Boolean(document.querySelector('.collection-manage-panel .collection-manage-actions button'))"):
                raise RuntimeError("Collection settings actions did not open")
            evaluate("document.querySelector('.collection-manage-panel .collection-manage-actions button').focus()")
            press(" ", "Space", 32, " ")
            if not evaluate("document.querySelector('#workbench-collection-dialog form [name=name]')?.value==='Fixture Collection A'"):
                raise RuntimeError("keyboard activation did not open the edit form with the current Collection name")
            if not evaluate("document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]').id"):
                raise RuntimeError("Collection edit dialog has no accessible title")
            press("a", "KeyA", 65, modifiers=2)
            call("Input.insertText", {"text": "Keyboard-edited Collection"}, session)
            for _ in range(6):
                press("Tab", "Tab", 9)
            if not evaluate("document.activeElement.matches('#workbench-collection-dialog button[type=submit]')"):
                raise RuntimeError("Collection edit form keyboard sequence did not reach Save")
            press(" ", "Space", 32, " ")
            for _ in range(60):
                if evaluate("!document.querySelector('#workbench-collection-dialog').open"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("keyboard did not save edited Collection")
            if not evaluate("window.testRequests.some(request=>request.path==='/api/v1/collections/collection-a'&&request.method==='PATCH'&&JSON.parse(request.body).name==='Keyboard-edited Collection')"):
                raise RuntimeError("keyboard-edited Collection was not sent to the Collection API")

            evaluate("document.querySelector('[data-collection-node] .workbench-context-button').click()")
            if not evaluate("Boolean(document.querySelector('.collection-danger-button'))"):
                raise RuntimeError("Collection delete action did not render")
            evaluate("document.querySelector('.collection-danger-button').focus()")
            press(" ", "Space", 32, " ")
            if not evaluate("document.querySelector('#workbench-collection-dialog h2')?.textContent.includes('Xóa bộ sưu tập này')"):
                raise RuntimeError("keyboard activation did not open the delete-impact confirmation")
            if not evaluate("document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]').id"):
                raise RuntimeError("Collection delete dialog has no accessible title")
            evaluate("document.querySelector('#workbench-collection-dialog .button-primary').focus()")
            press(" ", "Space", 32, " ")
            for _ in range(60):
                if evaluate("!document.querySelector('#workbench-collection-dialog').open"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("keyboard did not confirm Collection deletion")
            if not evaluate("window.testRequests.some(request=>request.path==='/api/v1/collections/collection-a'&&request.method==='DELETE')"):
                raise RuntimeError("keyboard-confirmed Collection deletion was not sent to the Collection API")

            evaluate("document.querySelector('#collection-create').focus();document.querySelector('#detail-dialog').showModal()")
            if not evaluate("document.querySelector('#detail-dialog').open"):
                raise RuntimeError("detail dialog did not open")
            if not evaluate("document.querySelector('#detail-dialog').getAttribute('aria-labelledby')==='detail-title'&&document.querySelector('#detail-dialog [data-close]').getAttribute('aria-label')"):
                raise RuntimeError("keyword detail dialog does not expose an accessible name and close action")
            evaluate("document.querySelector('#detail-dialog [data-close]').focus()")
            press("Tab", "Tab", 9)
            if not evaluate("document.querySelector('#detail-dialog').contains(document.activeElement)"):
                raise RuntimeError("Tab escaped the keyword detail dialog")
            press("Tab", "Tab", 9, modifiers=8)
            if not evaluate("document.querySelector('#detail-dialog').contains(document.activeElement)"):
                raise RuntimeError("Shift+Tab escaped the keyword detail dialog")
            press("Escape", "Escape", 27)
            if evaluate("document.querySelector('#detail-dialog').open || document.activeElement.id!=='collection-create'"):
                raise RuntimeError("Escape did not close keyword detail and return focus")

            evaluate("window.__workbenchDetailTrigger=document.querySelector('#workbench-rows button');window.__workbenchDetailTrigger.click()")
            for _ in range(60):
                if evaluate("document.querySelector('#workbench-detail')?.getAttribute('role')==='region' && document.querySelector('#workbench-detail details') && document.querySelector('#workbench-detail').getAttribute('aria-labelledby')===document.querySelector('#workbench-detail [id$=title]')?.id"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("keyword details dialog did not expose its accessible title")
            press("Escape", "Escape", 27)
            time.sleep(0.06)
            inspector_escape = evaluate("(()=>{const inspector=document.querySelector('#workbench-detail');return JSON.stringify({details:!!inspector.querySelector('details'),active:document.activeElement?.outerHTML?.slice(0,180),trigger:window.__workbenchDetailTrigger?.outerHTML?.slice(0,180),triggerConnected:window.__workbenchDetailTrigger?.isConnected,viewHidden:document.querySelector('[data-view=collections]')?.hidden})})()")
            if evaluate("document.querySelector('#workbench-detail').querySelector('details') || document.activeElement!==window.__workbenchDetailTrigger"):
                raise RuntimeError(f"Escape did not clear the keyword inspector and return focus: {inspector_escape}")

            evaluate("location.hash='#runs';window.dispatchEvent(new Event('hashchange'))")
            for _ in range(60):
                if evaluate("Boolean(document.querySelector('#run-history button[aria-controls=run-history-detail]'))"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("Run History did not render its detail action")
            evaluate("document.querySelector('#run-history button[aria-controls=run-history-detail]').focus()")
            press(" ", "Space", 32, " ")
            for _ in range(60):
                if evaluate("!document.querySelector('#run-history-detail').hidden && document.activeElement.id==='run-history-detail'"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("keyboard activation did not focus the accessible Run History detail region: " + str(evaluate("JSON.stringify({active:document.activeElement?.id,detail:document.querySelector('#run-history-detail')?.outerHTML,requests:window.testRequests.filter(request=>request.path.includes('/api/v1/runs/history'))})")))
            press("Escape", "Escape", 27)
            if not evaluate("document.querySelector('#run-history-detail').hidden && document.activeElement.matches('#run-history button[aria-controls=run-history-detail]')"):
                raise RuntimeError("Escape did not close Run History details and return focus to the opener")

            evaluate("location.hash='#sources';window.dispatchEvent(new Event('hashchange'))")
            for _ in range(60):
                if evaluate("!document.querySelector('[data-view=sources]').hidden"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("keyboard disclosure check could not navigate to Source Center")
            source_selector = "#source-ready-list .source-list-item, #source-locked-list .source-list-item"
            for _ in range(60):
                if evaluate(
                    f"document.querySelectorAll('{source_selector}').length >= 2"
                ):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("Source Center did not render keyboard-operable source selectors")
            evaluate(
                "window.__keyboardSourceButtons=[...document.querySelectorAll('"
                + source_selector
                + "')];window.__keyboardSourceTarget=window.__keyboardSourceButtons.at(-1);"
                + "window.__keyboardSourceTarget.focus()"
            )
            press(" ", "Space", 32, " ")
            if not evaluate(
                "window.__keyboardSourceTarget.getAttribute('aria-pressed')==='true' && "
                "document.querySelectorAll('.source-list-item[aria-pressed=true]').length===1 && "
                "document.querySelector('#source-center-detail h2')?.textContent==="
                "window.__keyboardSourceTarget.querySelector('strong')?.textContent"
            ):
                raise RuntimeError("Space did not select the Source Center item and update its accessible detail region")

            evaluate("location.hash='#algorithms';window.dispatchEvent(new Event('hashchange'))")
            for _ in range(60):
                if evaluate("Boolean(document.querySelector('#algorithm-catalog details summary'))"):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError("algorithm registry disclosure did not render")
            evaluate("document.querySelector('#algorithm-catalog details summary').focus()")
            press(" ", "Space", 32, " ")
            if not evaluate("document.querySelector('#algorithm-catalog details').open"):
                raise RuntimeError("Space did not open the algorithm result disclosure")
            press(" ", "Space", 32, " ")
            if not evaluate("!document.querySelector('#algorithm-catalog details').open"):
                raise RuntimeError("Space did not close the algorithm result disclosure")

            evaluate("location.hash='#overview';document.querySelector('[data-dashboard-tab=overview]').focus()")
            call("Input.dispatchKeyEvent", {"type":"keyDown","key":"ArrowRight","code":"ArrowRight","windowsVirtualKeyCode":39,"nativeVirtualKeyCode":39}, session)
            if not evaluate("document.querySelector('[data-dashboard-tab=analysis]').getAttribute('aria-selected')==='true'"):
                raise RuntimeError("ArrowRight did not select Analysis tab")
            for width in (320, 375):
                call(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": width, "height": 820, "deviceScaleFactor": 1, "mobile": True},
                    session,
                )
                for view in (
                    "overview",
                    "analysis",
                    "collections",
                    "sources",
                    "runs",
                    "algorithms",
                    "quality",
                    "research",
                    "settings",
                ):
                    evaluate(
                        "location.hash='"
                        + "#"
                        + view
                        + "';window.dispatchEvent(new Event('hashchange'))"
                    )
                    if evaluate("document.documentElement.scrollWidth > innerWidth"):
                        raise RuntimeError(str(width) + "px horizontal overflow on " + view)
            evaluate(
                "document.querySelector('[data-theme-toggle]').click();document.querySelector('[data-locale-toggle]').click()"
            )
            if evaluate(
                "document.documentElement.dataset.theme!=='dark' || document.documentElement.lang!=='en'"
            ):
                raise RuntimeError("theme or locale control failed on mobile")
            evaluate("document.querySelector('[data-theme-toggle]').focus()")
            for event in ("keyDown", "keyUp"):
                call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": event,
                        "key": " ",
                        "code": "Space",
                        "windowsVirtualKeyCode": 32,
                        "nativeVirtualKeyCode": 32,
                        "text": " ",
                    },
                    session,
                )
            if evaluate("document.documentElement.dataset.theme!=='light'"):
                raise RuntimeError("Space did not activate the theme control")
            print(
                "Chrome DevTools: keyboard Collection create/edit/delete, form Escape/focus restore, detail Escape, 320/375px all views, theme and locale: PASS"
            )
        finally:
            if os.name == "nt":
                browser.close()
            else:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                os.close(p2c_w)
                os.close(c2p_r)
            frontend_server.__exit__(None, None, None)


if __name__ == "__main__":
    main()
