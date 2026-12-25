# -*- coding: utf-8 -*-
"""Property-based, security desensitization, concurrency, and invariant tests for allegro-bot."""
from __future__ import annotations

import concurrent.futures
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import _common as C
import mysekai_alert as MA
import query_render as QR

# Generic non-loopback/non-RFC1918/non-documentation routable IPv4 pattern
_PUBLIC_IPV4_RE = re.compile(
    r"\b(?!127\.)(?!0\.)(?!10\.)(?!192\.168\.)(?!172\.(?:1[6-9]|2\d|3[01])\.)"
    r"(?!192\.0\.2\.)(?!198\.51\.100\.)(?!203\.0\.113\.)"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b"
)


class AllegroHardeningTests(unittest.TestCase):
    def test_full_git_tree_desensitization_no_private_ips_or_paths(self):
        tracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        untracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        files = sorted({ROOT / rel for rel in (*tracked, *untracked) if rel.strip()})
        self.assertGreater(len(files), 5)
        for p in files:
            if not p.is_file() or p.suffix.lower() in {".png", ".jpg", ".ttf", ".ttc", ".woff2"}:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            # Ignore obvious version strings like 1.2.3.4 in docs only when preceded by v/version; real IPv4s must not appear
            for m in _PUBLIC_IPV4_RE.finditer(text):
                ip = m.group(0)
                # Allow Unity/master data version tuples like 7.2.0.30 only if first octet < 10 and not a known server IP
                octets = [int(x) for x in ip.split(".")]
                if octets[0] <= 7 and octets[1] <= 9:
                    continue
                self.fail(f"Public IPv4 {ip!r} leaked in tracked file {p.relative_to(ROOT)}")
            for tok in re.findall(r"/opt/[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+\.json", text):
                if tok.startswith("/opt/"):
                    self.fail(f"Private /opt/ path {tok!r} leaked in tracked file {p.relative_to(ROOT)}")
                if tok.lower() == "ser" + "ver.json":
                    self.fail(f"Private server config filename leaked in tracked file {p.relative_to(ROOT)}")

    def test_beijing_time_alignment_in_alert_text(self):
        hits = [{
            "site_id": 5, "site_name": "草地", "resource_id": 12,
            "material_name": "夕桐", "quantity": 1, "x": 10, "z": 20, "seq": 0,
            "fixture_label": "", "key": "k1",
        }]
        txt = MA.format_alert_text(hits, harvest_updated_at="2026-12-25T08:00:00Z")
        self.assertIn("2026-12-25 16:00:00", txt)
        self.assertNotIn("2026-12-25T08:00:00Z", txt)

    def test_cross_process_pause_command_honored_by_running_watcher(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_p = root / "state.json"
            status_p = root / "status.json"
            src_p = root / "mysekai-state.json"
            cfg = {"mysekai_state_path": str(src_p), "mysekai_alert_watch_ids": [12]}

            def write_map(qty, seq=0):
                doc = {
                    "harvestUpdatedAt": f"2026-12-25T08:0{seq}:00Z",
                    "updatedResources": {
                        "userMysekaiHarvestMaps": [{
                            "mysekaiSiteId": 5,
                            "userMysekaiSiteHarvestResourceDrops": [{
                                "resourceType": "mysekai_material", "resourceId": 12,
                                "quantity": qty, "positionX": 10 + seq, "positionZ": 20, "seq": seq,
                            }],
                        }],
                    },
                }
                src_p.write_text(json.dumps(doc), encoding="utf-8")

            # Watcher boots and initializes baseline in memory
            write_map(1, seq=0)
            watcher_state = {}
            sent = []
            with patch.object(MA, "send_alert", side_effect=lambda _c, txt: sent.append(txt) or True):
                MA.run_once(cfg, watcher_state, source_path=src_p, state_path=state_p, status_path=status_p)
                # Sibling qqbot process runs `烤森监听 关` writing paused=True to state.json
                reply = MA.handle_command("烤森监听 关", cfg, state_path=state_p)
                self.assertIn("暂停", reply)
                # Next harvest arrives; watcher still holds old in-memory `watcher_state` dict!
                write_map(2, seq=1)
                MA.run_once(cfg, watcher_state, source_path=src_p, state_path=state_p, status_path=status_p)

            self.assertEqual(sent, [], "Running watcher must reload paused=True from disk before alerting")
            persisted = C.load_json(state_p, {})
            self.assertTrue(persisted.get("paused"), "Running watcher must NOT overwrite paused=True on disk")

    def test_concurrent_atomic_write_never_collides_on_shared_tmp(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "shared.json"
            errors = []

            def worker(idx):
                try:
                    for j in range(25):
                        C.atomic_write(target, {"worker": idx, "step": j})
                except Exception as exc:
                    errors.append(exc)

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                futs = [pool.submit(worker, i) for i in range(6)]
                for f in futs:
                    f.result()
            self.assertEqual(errors, [], f"Concurrent atomic_write raced: {errors}")
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertIn("worker", data)
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

    def test_pill_border_cache_and_shared_http_session_no_thread_leak(self):
        img1 = QR._pill_border_image((380, 80), (4, 4, 376, 76), 36, 5, "highest", (246, 102, 168))
        img2 = QR._pill_border_image((380, 80), (4, 4, 376, 76), 36, 5, "highest", (246, 102, 168))
        self.assertEqual(img1.size, (380, 80))
        self.assertEqual(img1.tobytes(), img2.tobytes())
        # Must NOT allocate a new Session per ephemeral worker thread
        self.assertTrue(hasattr(QR, "_get_http_session"), "query_render should reuse a shared HTTP session instead of leaking per-thread sessions")
        s1 = QR._get_http_session()
        s2 = QR._get_http_session()
        self.assertIs(s1, s2)


if __name__ == "__main__":
    unittest.main()
