"""No SMB server or GPU required. Run in this directory."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import setup as host


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for key, value in (("DATA",self.root/"data"),("CREDENTIALS",self.root/"credentials"),
                           ("FSTAB",self.root/"fstab"),
                           ("SERVER_FILE",self.root/"server.local")):
            setting = patch.object(host,key,value)
            setting.start()
            self.addCleanup(setting.stop)
        host.SERVER_FILE.write_text("192.0.2.1\n")
        self.shares={source:self.root/path.name for source,path in host.libraries().items()}
        if os.getuid():
            for key, value in (("UID",os.getuid()),("GID",os.getgid())):
                setting = patch.object(host,key,value)
                setting.start()
                self.addCleanup(setting.stop)

    def test_server(self):
        self.assertEqual(list(host.libraries()), ["//192.0.2.1/Shows","//192.0.2.1/Movies"])
        host.SERVER_FILE.write_text("192.0.2.1/other")
        with self.assertRaises(SystemExit):
            host.libraries()

    def test_persistent_entries(self):
        existing = "# existing host settings\n"
        rows = host.entries(existing,self.shares)
        self.assertEqual(len(rows),2)
        for line in rows:
            self.assertIn(" cifs ro,",line)
            self.assertIn("x-systemd.automount",line)
            self.assertNotIn("password=",line)
        self.assertEqual(host.entries(existing+"\n".join(rows),self.shares),[])
        with self.assertRaises(SystemExit):
            host.entries(rows[0].replace("ro,","rw,"),self.shares)

    def test_verify_share(self):
        source,target = next(iter(self.shares.items()))
        with patch("os.path.ismount",return_value=True), patch("subprocess.run") as run:
            for response in [source+" rw,nodev", "//elsewhere/share ro,nodev", ""]:
                with patch("subprocess.check_output",return_value=response),self.assertRaises(SystemExit):
                    host.mount_share(source,target)
            run.assert_not_called()
            with patch("subprocess.check_output",return_value=source+" ro,nodev"):
                host.mount_share(source,target)
            self.assertEqual(run.call_args.kwargs["user"],host.UID)

    def test_no_overmount(self):
        source,target = next(iter(self.shares.items()))
        target.mkdir()
        (target/"local").touch()
        with patch("subprocess.run") as run,self.assertRaises(SystemExit):
            host.mount_share(source,target)
        run.assert_not_called()

    def test_storage(self):
        host.storage()
        path=host.DATA/"auth/password"
        saved=path.read_bytes()
        host.storage()
        self.assertEqual(saved,path.read_bytes())
        self.assertEqual(len(saved.strip()),48)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(path.stat().st_uid,host.UID)
        for directory in host.DATA.iterdir():
            self.assertEqual(directory.stat().st_uid,host.UID)
        (host.DATA/"secrets").rmdir()
        (host.DATA/"secrets").symlink_to(self.root)
        with self.assertRaises(SystemExit):
            host.storage()

    @unittest.skipUnless(os.getuid()==0,"exercise numeric ownership in an isolated container")
    def test_private_login(self):
        with patch("sys.stdin.isatty",return_value=True), patch("builtins.input",side_effect=["reader",""]), \
                patch("getpass.getpass",return_value="test,with $ special"):
            host.credentials()
            host.credentials()
        self.assertEqual(host.CREDENTIALS.stat().st_mode & 0o777,0o600)
        self.assertIn("password=test,with $ special",host.CREDENTIALS.read_text())
        host.CREDENTIALS.chmod(0o644)
        with self.assertRaises(SystemExit):
            host.credentials()

    @unittest.skipUnless(shutil.which("docker"),"Docker Compose CLI required")
    def test_config(self):
        cfg=json.loads(subprocess.check_output(["docker","compose","config","--format","json"]))
        services=cfg["services"]
        for name in ("controller","ollama"):
            device=services[name]["deploy"]["resources"]["reservations"]["devices"][0]
            self.assertEqual(device["driver"],"nvidia")
            self.assertEqual(device["device_ids"],[os.environ.get("GPU_ID") or "0"])
            self.assertNotIn("ports",services[name])
        for name in ("controller","dashboard"):
            s=services[name]
            self.assertEqual(s["user"],"568:568")
            self.assertEqual(s["environment"]["LLM_MODEL"],"qwen3:30b-a3b")
            mounts={v["target"]:v for v in s["volumes"]}
            for target in ("/library/shows","/library/movies"):
                self.assertTrue(mounts[target]["read_only"])
                self.assertFalse(mounts[target].get("bind",{}).get("create_host_path"))
            self.assertEqual(mounts["/finished"].get("read_only",False),name=="dashboard")
            self.assertEqual("/secrets" in mounts,name=="dashboard")
        self.assertEqual(services["dashboard"]["ports"][0]["host_ip"],"127.0.0.1")
        self.assertEqual(services["controller"]["build"]["args"]["ENABLE_CUDA"],"1")
        self.assertNotIn("credentials=",json.dumps(cfg))


if __name__=="__main__":
    unittest.main()
