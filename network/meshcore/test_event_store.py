import hashlib
import math
import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from Crypto.PublicKey import ECC

from network.meshcore.event_store import MeshCoreStoreError, SQLiteMeshCoreEventStore
from network.meshcore.protocol import decode_event, encode_event, public_key_fingerprint
from network.meshcore.receiver import MeshCoreEventReceiver, StationRegistry
from network.triangulation import Bearing


def bearing_to(lat1, lon1, lat2, lon2):
    east = (lon2 - lon1) * 111_000 * math.cos(math.radians((lat1 + lat2) / 2))
    north = (lat2 - lat1) * 111_000
    return math.degrees(math.atan2(east, north)) % 360


class MeshCorePersistentStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "private", "meshcore.sqlite3")
        self.store = SQLiteMeshCoreEventStore(self.db_path, retention_days=30, max_rows=1000)
        self.private = ECC.generate(curve="Ed25519")
        self.public = self.private.public_key()
        self.fingerprint = public_key_fingerprint(self.public)
        self.now = int(datetime.now(timezone.utc).timestamp())
        self.observed = datetime.fromtimestamp(self.now - 10, timezone.utc)
        self.expires = datetime.fromtimestamp(self.now + 600, timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def make_decoded(self, *, station_id, event_id, event_type="sighting",
                     candidate_taxon="Vespa_velutina", confidence=0.9,
                     bearing_deg=None, sigma_deg=None):
        event = {
            "event_id": event_id,
            "station_id": station_id,
            "observed_at": self.observed.isoformat().replace("+00:00", "Z"),
            "expires_at": self.expires.isoformat().replace("+00:00", "Z"),
            "event_type": event_type,
            "candidate_taxon": candidate_taxon,
            "verification_status": "unverified",
            "confidence": confidence,
        }
        if bearing_deg is not None:
            event["bearing_deg"] = bearing_deg
            event["bearing_sigma_deg"] = sigma_deg
        packet = encode_event(event, self.private, now_epoch=self.now)
        decoded = decode_event(packet, {self.fingerprint: self.public}, now_epoch=self.now)
        return event, packet, decoded

    def test_duplicate_is_prevented_across_store_restart(self):
        _, packet, decoded = self.make_decoded(
            station_id="station-west", event_id="persistent-event-001"
        )
        first_receiver = MeshCoreEventReceiver(
            transport=object(),
            trusted_public_keys={self.fingerprint: self.public},
            trusted_station_keys={
                hashlib.sha256(b"station-west").digest()[:16].hex(): {self.fingerprint}
            },
            station_registry=StationRegistry({}),
            sink=self.store,
        )
        self.assertTrue(__import__("asyncio").run(first_receiver.handle_payload(packet)))
        self.assertEqual(self.store.count(), 1)

        reopened_store = SQLiteMeshCoreEventStore(self.db_path, retention_days=30, max_rows=1000)
        second_receiver = MeshCoreEventReceiver(
            transport=object(),
            trusted_public_keys={self.fingerprint: self.public},
            trusted_station_keys={
                hashlib.sha256(b"station-west").digest()[:16].hex(): {self.fingerprint}
            },
            station_registry=StationRegistry({}),
            sink=reopened_store,
        )
        self.assertFalse(__import__("asyncio").run(second_receiver.handle_payload(packet)))
        self.assertEqual(second_receiver.duplicate_count, 1)
        self.assertEqual(second_receiver.accepted_count, 0)
        self.assertEqual(reopened_store.count(), 1)

    def test_conflicting_same_event_id_is_rejected(self):
        _, _, decoded = self.make_decoded(
            station_id="station-west", event_id="persistent-event-002"
        )
        self.assertTrue(self.store(decoded, None))
        changed = dict(decoded, confidence=0.2)
        with self.assertRaises(MeshCoreStoreError):
            self.store(changed, None)
        self.assertEqual(self.store.count(), 1)

    def test_rejects_unapproved_extra_fields(self):
        _, _, decoded = self.make_decoded(
            station_id="station-west", event_id="persistent-event-003"
        )
        with self.assertRaises(MeshCoreStoreError):
            self.store(dict(decoded, image_path="private.jpg"), None)
        with self.assertRaises(MeshCoreStoreError):
            self.store(dict(decoded, latitude=51.2, longitude=6.8), None)
        self.assertEqual(self.store.count(), 0)

    def test_private_posix_storage_permissions(self):
        self.store(self.make_decoded(
            station_id="station-west", event_id="persistent-event-004"
        )[2], None)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.db_path)).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(self.db_path).st_mode), 0o600)

    @unittest.skipUnless(os.name == "posix", "POSIX directory permission semantics required")
    def test_rejects_group_or_world_writable_ancestor_before_creating_database(self):
        for mode in (0o770, 0o707):
            with self.subTest(mode=oct(mode)):
                shared = os.path.join(self.tmp.name, f"shared-{mode:o}")
                os.mkdir(shared)
                os.chmod(shared, mode)
                private = os.path.join(shared, "private")
                database = os.path.join(private, "events.sqlite3")
                with self.assertRaises(PermissionError):
                    SQLiteMeshCoreEventStore(database, retention_days=30, max_rows=1000)
                self.assertFalse(os.path.exists(private))

    @unittest.skipUnless(os.name == "posix", "POSIX sticky-bit semantics required")
    def test_allows_sticky_shared_ancestor_with_private_database_directory(self):
        shared = os.path.join(self.tmp.name, "sticky-shared")
        os.mkdir(shared)
        os.chmod(shared, 0o1777)
        database = os.path.join(shared, "private", "events.sqlite3")
        store = SQLiteMeshCoreEventStore(database, retention_days=30, max_rows=1000)
        self.assertEqual(store.count(), 0)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(database)).st_mode), 0o700)

    @unittest.skipUnless(os.name == "posix", "POSIX directory permission semantics required")
    def test_rejects_insecure_parent_before_creating_database(self):
        parent = os.path.join(self.tmp.name, "shared-parent")
        os.mkdir(parent, 0o755)
        os.chmod(parent, 0o755)
        database = os.path.join(parent, "events.sqlite3")

        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(database, retention_days=30, max_rows=1000)

        self.assertFalse(os.path.exists(database))
        self.assertEqual(stat.S_IMODE(os.stat(parent).st_mode), 0o755)

    @unittest.skipUnless(os.name == "posix", "POSIX symlink semantics required")
    def test_rejects_symlink_database_before_sqlite_open(self):
        link_path = self.db_path + ".link"
        os.symlink(self.db_path, link_path)
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(link_path, retention_days=30, max_rows=1000)

    @unittest.skipUnless(os.name == "posix", "POSIX hard-link semantics required")
    def test_rejects_hardlinked_database_before_sqlite_open(self):
        alias_path = self.db_path + ".alias"
        os.link(self.db_path, alias_path)
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(alias_path, retention_days=30, max_rows=1000)

    @unittest.skipUnless(os.name == "posix", "POSIX symlink semantics required")
    def test_rejects_symlinked_parent_directory(self):
        real_parent = os.path.join(self.tmp.name, "real-parent")
        os.mkdir(real_parent, 0o700)
        linked_parent = os.path.join(self.tmp.name, "linked-parent")
        os.symlink(real_parent, linked_parent)
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(
                os.path.join(linked_parent, "events.sqlite3"),
                retention_days=30,
                max_rows=1000,
            )
        self.assertFalse(os.path.exists(os.path.join(real_parent, "events.sqlite3")))

    def test_rejects_orphaned_sqlite_sidecar(self):
        orphan_path = os.path.join(self.tmp.name, "private", "orphan.sqlite3-wal")
        with open(orphan_path, "wb") as stream:
            stream.write(b"synthetic")
        database_path = orphan_path.removesuffix("-wal")
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(database_path, retention_days=30, max_rows=1000)
        self.assertFalse(os.path.exists(database_path))

    @unittest.skipUnless(os.name == "posix", "POSIX symlink semantics required")
    def test_rejects_symlinked_sqlite_sidecar(self):
        database_path = os.path.join(self.tmp.name, "private", "sidecar.sqlite3")
        with open(database_path, "wb") as stream:
            stream.write(b"")
        os.symlink(self.db_path, database_path + "-wal")
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(database_path, retention_days=30, max_rows=1000)

    def test_rejects_parent_traversal_without_creating_target(self):
        unsafe_path = os.path.join(
            self.tmp.name, "private", "..", "outside", "events.sqlite3"
        )
        with self.assertRaises(PermissionError):
            SQLiteMeshCoreEventStore(unsafe_path, retention_days=30, max_rows=1000)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "outside")))

    def test_receiver_resolves_station_and_store_persists_local_bearing(self):
        station_hash = hashlib.sha256(b"station-east").digest()[:16].hex()
        registry = StationRegistry({
            station_hash: {
                "station_id": "site-east",
                "latitude": 51.234,
                "longitude": 6.789,
            }
        })
        _, packet, decoded = self.make_decoded(
            station_id="station-east",
            event_id="persistent-bearing-001",
            event_type="bearing",
            bearing_deg=81.25,
            sigma_deg=2.5,
        )
        bearing = registry.bearing(decoded)
        self.assertTrue(self.store(decoded, bearing))
        rows = self.store.list_events()
        self.assertEqual(rows[0]["station_id"], "site-east")
        self.assertEqual(rows[0]["station_latitude"], 51.234)
        self.assertEqual(rows[0]["bearing_deg"], 81.25)
        self.assertNotIn("latitude", decoded)
        self.assertNotIn("longitude", decoded)

    def test_recent_bearings_triangulate_three_local_stations(self):
        target = (51.0000, 7.0000)
        stations = [
            ("station-a", "site-a", 51.0000, 6.9950),
            ("station-b", "site-b", 50.9960, 7.0040),
            ("station-c", "site-c", 51.0050, 7.0060),
        ]
        registry_entries = {}
        prepared = []
        for index, (raw_id, stable_id, latitude, longitude) in enumerate(stations):
            station_hash = hashlib.sha256(raw_id.encode("utf-8")).digest()[:16].hex()
            registry_entries[station_hash] = {
                "station_id": stable_id,
                "latitude": latitude,
                "longitude": longitude,
            }
            azimuth = bearing_to(latitude, longitude, *target)
            _, _, decoded = self.make_decoded(
                station_id=raw_id,
                event_id=f"triangulation-event-{index:02d}",
                event_type="bearing",
                bearing_deg=azimuth,
                sigma_deg=2.0,
            )
            prepared.append((decoded, registry_entries[station_hash]))

        registry = StationRegistry(registry_entries)
        for event, _ in prepared:
            self.assertTrue(self.store(event, registry.bearing(event)))

        estimate = self.store.triangulate_recent(window_seconds=1800)
        self.assertAlmostEqual(estimate.latitude, target[0], places=4)
        self.assertAlmostEqual(estimate.longitude, target[1], places=4)
        self.assertEqual(estimate.bearing_count, 3)
        self.assertEqual(estimate.status, "search_hypothesis")

    def test_bearing_requires_local_registry_resolution(self):
        _, _, decoded = self.make_decoded(
            station_id="station-missing",
            event_id="persistent-bearing-missing",
            event_type="bearing",
            bearing_deg=90,
            sigma_deg=3,
        )
        with self.assertRaises(MeshCoreStoreError):
            self.store(decoded, None)

    def test_list_limit_is_bounded(self):
        with self.assertRaises(ValueError):
            self.store.list_events(501)

    def test_boolean_schema_and_non_finite_confidence_are_rejected(self):
        _, _, decoded = self.make_decoded(
            station_id="station-west", event_id="persistent-event-types"
        )
        with self.assertRaises(MeshCoreStoreError):
            self.store(dict(decoded, schema_version=True), None)
        with self.assertRaises(MeshCoreStoreError):
            self.store(dict(decoded, confidence=float("nan")), None)

    def test_bearing_requires_signed_bearing_fields(self):
        _, _, decoded = self.make_decoded(
            station_id="station-west", event_id="persistent-bearing-contract",
            event_type="bearing", bearing_deg=90, sigma_deg=2,
        )
        decoded.pop("bearing_deg")
        with self.assertRaises(MeshCoreStoreError):
            self.store(decoded, None)

    def test_local_resolved_bearing_must_match_signed_packet(self):
        station_hash = hashlib.sha256(b"station-east").digest()[:16].hex()
        registry = StationRegistry({
            station_hash: {
                "station_id": "site-east",
                "latitude": 51.234,
                "longitude": 6.789,
            }
        })
        _, _, decoded = self.make_decoded(
            station_id="station-east", event_id="persistent-bearing-mismatch",
            event_type="bearing", bearing_deg=81.25, sigma_deg=2.5,
        )
        valid = registry.bearing(decoded)
        modified = Bearing(
            station_id=valid.station_id,
            latitude=valid.latitude,
            longitude=valid.longitude,
            azimuth_deg=valid.azimuth_deg + 1,
            sigma_deg=valid.sigma_deg,
            observed_at=valid.observed_at,
        )
        with self.assertRaises(MeshCoreStoreError):
            self.store(decoded, modified)

    def test_expired_bearing_is_excluded_from_recent_triangulation(self):
        station_hash = hashlib.sha256(b"station-expiry").digest()[:16].hex()
        registry = StationRegistry({
            station_hash: {
                "station_id": "site-expiry",
                "latitude": 51.234,
                "longitude": 6.789,
            }
        })
        _, _, decoded = self.make_decoded(
            station_id="station-expiry", event_id="persistent-bearing-expiry",
            event_type="bearing", bearing_deg=81.25, sigma_deg=2.5,
        )
        self.store(decoded, registry.bearing(decoded))
        expired_at = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        with self.store._db() as db:
            db.execute(
                "UPDATE radio_events SET expires_at = ? WHERE event_id = ?",
                (expired_at, decoded["event_id"]),
            )
        self.assertEqual(self.store.recent_bearings(window_seconds=1800), [])

    def test_live_replay_records_are_not_evicted_when_store_is_full(self):
        full_store = SQLiteMeshCoreEventStore(
            os.path.join(self.tmp.name, "capacity", "events.sqlite3"),
            retention_days=30,
            max_rows=100,
        )
        first_event = None
        for index in range(100):
            _, _, decoded = self.make_decoded(
                station_id="capacity-station",
                event_id=f"capacity-event-{index:03d}",
            )
            full_store(decoded, None)
            if index == 0:
                first_event = decoded
        _, _, overflow = self.make_decoded(
            station_id="capacity-station", event_id="capacity-event-overflow"
        )
        self.assertEqual(full_store.count(), 100)
        self.assertFalse(full_store(first_event, None))
        with self.assertRaises(MeshCoreStoreError):
            full_store(overflow, None)
        self.assertEqual(full_store.count(), 100)

    def test_retention_shorter_than_packet_ttl_is_rejected(self):
        with self.assertRaises(ValueError):
            SQLiteMeshCoreEventStore(
                os.path.join(self.tmp.name, "too-short", "events.sqlite3"),
                retention_days=6,
                max_rows=100,
            )


if __name__ == "__main__":
    unittest.main()
