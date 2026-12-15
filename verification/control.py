"""Run python -m verification.control for a disposable GL desktop and shell client."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def host():
    assert Path.home().resolve().parent == (Path.cwd()/".artifacts").resolve()
    import glfw
    from strata.app.window import App
    from strata.ai.auth import Account
    from strata.cli import main
    from unittest.mock import patch
    assert glfw.init()
    glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
    with patch.object(App, "_scan_substance"), patch.object(Account, "start"):
        return main(["control", "start"])


def check(root):
    def call(*args, steps=None, error=None):
        if steps is not None:
            args = ("run", "-", *args)
        result = subprocess.run([sys.executable, "-m", "strata", "control", *args],
                                input=json.dumps(steps) if steps is not None else "",
                                capture_output=True, text=True, timeout=30)
        if error:
            assert result.returncode == 2 and error in result.stderr, result
            return
        assert result.returncode == 0, result
        return json.loads(result.stdout)
    session = root / ".strata/control/default/session.json"
    call("state", error="control start")
    with subprocess.Popen([sys.executable, "-m", "verification.control", "--host"]) as process:
        try:
            until = time.monotonic() + 45
            while not session.exists():
                assert process.poll() is None and time.monotonic() < until, "No desktop session"
                time.sleep(.1)
            names = call("list")
            print(len(names), "desktop operations", flush=True)
            assert "layer.add_fill" in names and "engine.set_projection" in names
            assert "stack" in call("guide","--get","start")
            assert not call("schema", "file.save")["enabled"]
            call("layer.add_fill", error="Step 1")
            assert call("ui.items", "query=New project")
            call("ui.click", "label=+  New project  (Ctrl+N)")
            assert call("ui.items", "window=New Project")
            call("ui.click", "label=Cancel", "window=New Project")
            call("project.new", "mesh=Rounded Cube", "resolution=128", "ao_samples=4")
            initial = call("state", "--get", "layer")
            call(steps=["layer.add_fill", "bad.action"], error="Invalid step 2")
            assert initial == call("state", "--get", "layer")
            fill = call("--get", "layer", steps=["layer.add_fill", ["properties", {"values":{"name":"Steel","metal":1.}}],
                        ["engine.set_projection", {"layer":"selected","rotation":12.}], "layer.mask_white", "state"])
            assert fill != initial and call("layer.info", "--get", "metal") == 1
            call("project.close", error="Save changes")
            call("brush", "flow=2", error="out of range")
            call("camera", "axis=+z")
            call("brush", "flow=0.3", "radial_count=6")
            assert call("brush", "--get", "flow") == .3
            fx = call("effect.add", "kind=invert", "mask=true")
            call("properties","target=effect","effect="+fx,'values={"blend":1000}',error="out of range")
            call("--quiet", steps=[["engine.copy_effect",{"effect":fx}],["engine.remove_effect",{"effect":fx}]])
            assert len(call("layer.info", "--get", "mask_effects")) == 1
            call("transaction", 'edits=[{"values":{"name":"Wrong"}},{"values":{"pid":"bad"}}]',
                 error="protected")
            assert call("layer.info","--get","name") == "Steel"
            assert call("transaction", 'edits=[{"values":{"name":"Steel 2"}},{"values":{"rough":0.2}}]')
            call("edit.undo")
            assert call("layer.info","--get","name") == "Steel"
            call(steps=[["layer.multi",{"layers":[fill,initial]}],"layer.group","edit.undo","edit.redo"])
            assert call("layer.info", "--get", "kind") == "group"
            assert call("stack")[0][1] == "group"
            call("layer.ungroup")
            call("ui.input", 'events=[["key","Ctrl+Z"]]')
            assert call("layer.info", "--get", "kind") == "group"
            call("bake", 'settings={"ao_samples":3}')
            assert call("read","key=bake","--get","ao_samples") == 3
            call("asset.save","kind=brushes","name=Test")
            brush = call("asset.list","kind=brushes","--get","0.1")
            call("asset.apply","kind=brushes","path="+brush)
            folder = str(root/"textures")
            plan = call("textures.plan","folder="+folder,"size=64")
            assert len(plan) == len(call("textures.export","folder="+folder,"size=64"))
            assert all(Path(entry["path"]).is_file() for entry in plan)
            result = call(steps=["layer.add_paint","tool.paint",
                                ["brush.view_path",{"points":[[.5,.5],[.52,.52]]}]])
            assert result["hits"] == 2
            assert call("pick","x=0.5","y=0.5","--get","set") == 0
            assert call("stroke", "points=[[0.5,0.5,0.2],[0.55,0.5,1],null,[0.4,0.5]]") == 3
            call("preview","channel=roughness","size=64","--png",str(root/"rough.png"))
            assert (root/"rough.png").read_bytes().startswith(b"\x89PNG")
            assert call("fill","x=0.5","y=0.5")
            call("mesh.export","path="+str(root/"mesh.obj"))
            assert (root/"mesh.obj").is_file()
            call("material.fill","name=Top","metal=1")
            call("set","rough=0.4")
            assert call("layer.info","--get","rough") == .4
            call("engine.enable_tiles")
            assert call("read","key=tiles") == [{"u":0,"v":0}]
            call("engine.assign_tile_sequence","layer=selected","channel=C",
                 "paths="+json.dumps({"1001":plan[0]["path"]}))
            for kind in ("viewport","ui.screen"):
                path = root / (kind+".png")
                call(kind,"--png",str(path))
                assert path.read_bytes().startswith(b"\x89PNG")
            path = root / "test.strata"
            call("project.save","path="+str(path))
            call("project.close")
            call("project.load","path="+str(path))
            assert call("state","--get","sets") > 0
            call("project.close")
            call("file.open","paths="+str(path))
            until = time.monotonic()+15
            while call("state","--get","busy"):
                assert time.monotonic() < until
            assert call("state","--get","sets") > 0
            call("file.quit")
            assert process.wait(15) == 0
            assert not session.exists()
        finally:
            if process.poll() is None:
                process.terminate()
    print("Desktop CLI passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--host"]:
        raise SystemExit(host())
    Path(".artifacts").mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=".artifacts", prefix="control-")).resolve()
    for key in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","CODEX_HOME","CLAUDE_CONFIG_DIR"):
        os.environ[key] = str(root)
    for key in ("STRATA_RESOURCE_CACHE","STRATA_LIBRARY","STRATA_SUBSTANCE_CACHE"):
        os.environ[key] = str(root / key)
    check(root)
