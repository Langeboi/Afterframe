"""Integration checks with Compose v2. No daemon, GPU or network is required."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import deploy

BASE = Path(__file__).resolve().parent


class Deployment(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "project"
        self.repo.mkdir()
        for name in ("deploy.py", "compose.yaml"):
            shutil.copy(BASE/name, self.repo/name)
        shutil.copytree(BASE/"afterframe-solo", self.repo/"afterframe-solo",
                        ignore=shutil.ignore_patterns("sample","solo-data",".env","__pycache__"))
        self.tv, self.movies = self.root/"TV Shows", self.root/"movies"
        self.tv.mkdir()
        self.movies.mkdir()
        self.data = self.root/"data"
        self.env = {k:v for k,v in os.environ.items()
                    if k in {"HOME","PATH","DOCKER_CONFIG","XDG_CONFIG_HOME"}}
        self.config = dict(ROOT=self.data, TV_SHARE=self.tv, MOVIE_SHARE=self.movies,
                           APP_UID=os.getuid() or 568, APP_GID=os.getgid() or 568,
                           SUBTITLE_LANGUAGE="da", SETTLE_SECONDS=12)
        self.write()

    def write(self):
        (self.repo/".env").write_text("".join(f"{k}={v}\n" for k,v in self.config.items()))

    def deploy(self, action, success=True):
        result = subprocess.run([sys.executable, self.repo/"deploy.py", action],
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def test_reset_requires_explicit_deletion_and_stops_writers_first(self):
        self.assertIn("reset --delete-shorts",self.deploy("reset",False).stderr)
        from unittest.mock import patch
        for fail in (True,False):
            calls=[]
            def run(args,**kwargs):
                calls.append(args[1:])
                if fail and "reset_queue.py" in args:
                    raise subprocess.CalledProcessError(1,args)
                return subprocess.CompletedProcess(args,0)
            with patch.object(deploy,"HERE",self.repo),patch.object(deploy.os,"chdir"), \
                    patch.object(deploy.Path,"is_file",return_value=True), \
                    patch.object(deploy,"compose_command",return_value=["compose"]), \
                    patch.object(deploy,"settings",return_value=()),patch.object(deploy,"prepare"), \
                    patch.object(subprocess,"run",side_effect=run), \
                    patch.object(sys,"argv",["deploy.py","reset","--delete-shorts"]):
                if fail:
                    with self.assertRaises(subprocess.CalledProcessError),patch.object(sys,"stderr"):
                        deploy.main()
                else:
                    deploy.main()
            self.assertEqual(calls[3],["build","studio"])
            self.assertEqual(calls[4],["stop","dashboard","controller"])
            self.assertEqual(calls[5],["run","--rm","--no-deps","controller","python","reset_queue.py","--delete-shorts"])
            self.assertEqual(calls[6:],[] if fail else [["up","-d","--no-build"],["ps"]])

    def test_shorts_start_when_the_studio_cannot_be_built(self):
        from unittest.mock import patch
        calls=[]
        def run(args,**kwargs):
            calls.append(args[1:])
            return subprocess.CompletedProcess(args,int(args[1:]==["build","studio"]))
        with patch.object(deploy,"HERE",self.repo),patch.object(deploy.os,"chdir"), \
                patch.object(deploy.Path,"is_file",return_value=True), \
                patch.object(deploy,"compose_command",return_value=["compose"]), \
                patch.object(deploy,"settings",return_value=()),patch.object(deploy,"prepare"), \
                patch.object(subprocess,"run",side_effect=run),patch.object(sys,"stderr"), \
                patch.object(sys,"argv",["deploy.py","up"]):
            deploy.main()
        self.assertEqual(calls[-2:],[["up","-d","--no-build","--scale","studio=0"],["ps"]])

    def test_password_runs_in_dashboard_only(self):
        from unittest.mock import patch
        with patch.object(deploy,"HERE",self.repo), patch.object(deploy.os,"chdir"), \
                patch.object(deploy.Path,"is_file",return_value=True), \
                patch.object(deploy,"compose_command",return_value=["docker","compose"]), \
                patch.object(sys,"argv",["deploy.py","password"]), patch.object(subprocess,"run") as run:
            deploy.main()
        run.assert_called_once_with(["docker","compose","exec","dashboard","python","dashboard_password.py"],check=True)

    def test_prepare_twice(self):
        self.deploy("check")
        self.assertFalse(self.data.exists())
        self.deploy("prepare")
        password = self.data/"auth/password"
        saved = password.read_text()
        self.assertEqual(len(saved.strip()), 48)
        self.assertEqual(password.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(saved.strip(), self.deploy("prepare").stdout)
        self.assertEqual(saved, password.read_text())
        record="$afterframe$scrypt$v1$"+"A"*64
        password.write_text(record)
        self.assertIn("saved password",self.deploy("prepare").stdout)
        self.assertEqual(password.read_text(),record)
        self.assertFalse(any(self.tv.iterdir()))
        self.assertFalse(any(self.movies.iterdir()))

    def test_custom_output(self):
        target = self.root / "NAS shorts"
        self.config["FINISHED_DIR"] = target
        self.write()
        self.deploy("prepare", False)
        self.assertFalse(target.exists())
        target.mkdir()
        self.assertIn(str(target), self.deploy("check").stdout)
        services = json.loads(subprocess.check_output([*deploy.compose_command(),"config","--format","json"],
                                                     cwd=self.repo,env=self.env))["services"]
        for name in ("controller","dashboard"):
            auth = [v for v in services[name]["volumes"] if v["target"]=="/auth"]
            self.assertEqual(len(auth),int(name=="dashboard"))
            if auth:
                self.assertFalse(auth[0].get("read_only",False))
            mount = next(v for v in services[name]["volumes"] if v["target"]=="/finished")
            self.assertEqual(mount["source"],str(target))
            self.assertEqual(mount.get("read_only",False),name=="dashboard")
            self.assertFalse(mount.get("bind",{}).get("create_host_path"))
        self.config["FINISHED_DIR"] = self.tv
        self.write()
        self.deploy("check",False)

    def test_missing_and_overlapping(self):
        self.movies.rmdir()
        self.deploy("prepare", False)
        self.assertFalse(self.movies.exists())
        self.config["MOVIE_SHARE"] = self.tv
        self.write()
        self.deploy("prepare", False)
        self.assertFalse(self.data.exists())

    def fake_client(self, name, script):
        executable = self.root/name
        executable.write_text("#!/bin/sh\n" + script + "\n")
        executable.chmod(0o755)
        self.env["PATH"] = str(self.root)

    def test_missing_plugin(self):
        self.fake_client("docker", "echo 'unknown flag: --env-file' >&2; exit 125")
        result = self.deploy("up", False)
        self.assertIn("Docker Compose 2.24", result.stderr)
        self.assertIn("docker-compose-plugin", result.stderr)
        self.assertNotIn("unknown flag", result.stderr)
        self.assertFalse(self.data.exists())

    def test_old_compose(self):
        self.fake_client("docker", "echo v2.9.9")
        self.fake_client("docker-compose", "echo 1.29.2")
        result = self.deploy("check", False)
        self.assertIn("v2.9.9 is too old", result.stderr)
        self.assertIn("1.29.2 is too old", result.stderr)

    def test_standalone_fallback(self):
        self.fake_client("docker", "exit 125")
        self.fake_client("docker-compose", """
if [ "$1" = version ]; then echo v2.24.0; exit 0; fi
test "$*" = '--env-file .env -f compose.yaml config --format json' || exit 1
echo '{"services":{"controller":{"user":"0:0"}}}'
""")
        result = self.deploy("check", False)
        self.assertIn("Using docker-compose v2.24.0", result.stdout)
        self.assertIn("APP_UID", result.stderr)
        self.assertFalse(self.data.exists())

    def test_nvidia_and_paths(self):
        result = subprocess.check_output([*deploy.compose_command(),"config","--format","json"],
                                         cwd=self.repo,env=self.env)
        services = json.loads(result)["services"]
        for name in ("ollama", "controller", "studio"):
            devices = services[name]["deploy"]["resources"]["reservations"]["devices"]
            self.assertEqual(devices[0]["driver"], "nvidia")
        self.assertEqual(services["controller"]["build"]["args"]["ENABLE_CUDA"], "1")
        self.assertNotIn("ports", services["ollama"])
        # The studio has no password, so it must stay inside the network and see nothing but the models.
        self.assertNotIn("ports", services["studio"])
        self.assertEqual([v["target"] for v in services["studio"]["volumes"]], ["/models"])
        self.assertEqual(services["dashboard"]["ports"][0]["host_ip"], "127.0.0.1")
        for name in ("controller","dashboard"):
            s = services[name]
            self.assertEqual(s["environment"]["SUBTITLE_LANGUAGE"],"da")
            self.assertEqual(s["environment"]["SETTLE_SECONDS"],"12")
            by_target = {v["target"]:v for v in s["volumes"]}
            for target, path in [("/library/shows",self.tv),("/library/movies",self.movies)]:
                self.assertEqual(by_target[target]["source"],str(path))
                self.assertTrue(by_target[target]["read_only"])
                self.assertFalse(by_target[target].get("bind",{}).get("create_host_path"))


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        sys.exit("To check your installation run python3 deploy.py check. This file runs developer tests.")
    unittest.main()
