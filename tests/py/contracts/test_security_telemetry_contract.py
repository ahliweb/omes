"""Contract-level tests for contracts/security-telemetry/v1 (issue #377, ADR-0037).

ADR-0037 is PROPOSED and these are wire contracts only: no collector, sanitiser or
producer exists. The tests pin the allowlist shape that the contracts promise:

- every object is closed and every string, array and number is bounded;
- no schema declares a field that could carry database content, queries,
  credentials, headers, bodies, raw log lines, raw addresses, file content or a
  command (guard C1 keys included);
- the classification vocabulary is the existing ai-egress one (never widened) and
  `SECURITY_TELEMETRY` is a domain tag only;
- the shared identifier model equals the correlation envelope's;
- every invalid fixture is rejected for its stated reason, every semantic fixture is
  schema-valid but rejected by the reference checker for its stated reason, and no
  canary text appears in a valid fixture.

Canary values are deliberately synthetic (`CANARY-NOT-A-SECRET`): they must never
look like a real secret, because a secret scanner failing on a fixture breaks every
branch.
"""
import datetime
import json
import re
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401  (sets sys.path)

from jobs import schema as schema_mod  # noqa: E402
from . import security_telemetry_reference as st  # noqa: E402
from privacy import egress_policy  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
DIR = REPO_ROOT / "contracts" / "security-telemetry" / "v1"
FIXTURES = DIR / "fixtures"
NAMES = sorted(st.SCHEMA_BY_RECORD_TYPE.values())
SCHEMAS = {name: json.loads((DIR / f"{name}.schema.json").read_text(encoding="utf-8")) for name in NAMES}
ENVELOPE = json.loads((REPO_ROOT / "contracts" / "observability" / "v1" / "correlation-envelope.schema.json").read_text(encoding="utf-8"))
EGRESS_REQUEST = json.loads((REPO_ROOT / "contracts" / "ai-egress" / "v1" / "egress-decision-request.schema.json").read_text(encoding="utf-8"))

# Fixed clock for the reference checker: valid fixtures are dated 2026-12-09T03:00Z.
NOW = datetime.datetime(2026, 12, 9, 3, 5, 0, tzinfo=datetime.timezone.utc)
MAX_AGE = 900

C1_FORBIDDEN = frozenset({"command", "cmd", "shell", "script", "exec", "argv", "shell_command", "raw_command"})
CANARY = "CANARY-NOT-A-SECRET"


def keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from keys(item)


def property_names(node):
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            yield from props
        for value in node.values():
            yield from property_names(value)
    elif isinstance(node, list):
        for item in node:
            yield from property_names(item)


def nodes(node):
    """Every dict that DEFINES a schema node (has a type, enum, const or a combinator).

    A oneOf/anyOf branch without its own `type` is a refinement of a property that is
    defined elsewhere (for example the classification coupling rule), so it is not a
    definition and is skipped.
    """
    if isinstance(node, dict):
        if any(k in node for k in ("type", "enum", "const", "oneOf", "anyOf")):
            yield node
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                for child in value.values():
                    yield from nodes(child)
            elif key in ("oneOf", "anyOf") and isinstance(value, list):
                for branch in value:
                    if isinstance(branch, dict) and any(k in branch for k in ("type", "enum", "const")):
                        yield from nodes(branch)
            else:
                yield from nodes(value)
    elif isinstance(node, list):
        for item in node:
            yield from nodes(item)


def types_of(node):
    t = node.get("type")
    return t if isinstance(t, list) else ([t] if t else [])


def fixture_files(name, prefix):
    return sorted((FIXTURES / name).glob(f"{prefix}*.json"))


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def reason_of(path):
    return path.with_suffix("").with_suffix(".reason.txt").read_text(encoding="utf-8").strip()


class TestSchemaShape(unittest.TestCase):
    def test_six_schemas_exist_and_are_inside_the_supported_validator_subset(self):
        self.assertEqual(NAMES, ["collector-posture", "privacy-evidence", "recommendation",
                                 "reference-provenance", "security-event", "security-finding"])
        for schema in SCHEMAS.values():
            schema_mod.validate_schema(schema)

    def test_guard_c1_no_command_shell_or_argv_key(self):
        for name, schema in SCHEMAS.items():
            self.assertEqual(C1_FORBIDDEN & set(keys(schema)), set(), name)

    def test_no_schema_declares_a_forbidden_field(self):
        for name, schema in SCHEMAS.items():
            self.assertEqual(st.forbidden_schema_property_names(schema), [], name)
            self.assertEqual(C1_FORBIDDEN & set(property_names(schema)), set(), name)

    def test_no_field_is_named_like_a_credential_or_a_database_or_an_address(self):
        banned = ("token", "secret", "password", "credential", "authorization", "cookie", "passphrase",
                  "api_key", "private_key", "sql", "query", "connection", "dsn", "ip_", "_ip", "address",
                  "username", "header", "body", "prompt", "payload")
        for name, schema in SCHEMAS.items():
            for prop in property_names(schema):
                self.assertFalse(any(b in prop.lower() for b in banned), f"{name}: {prop}")

    def test_every_object_is_closed(self):
        for name, schema in SCHEMAS.items():
            for node in nodes(schema):
                if "object" in types_of(node):
                    self.assertIs(node.get("additionalProperties"), False, name)
            self.assertIs(schema.get("additionalProperties"), False, name)

    def test_every_string_array_and_integer_is_bounded(self):
        unbounded = re.compile(r"(\*|\+|\{[0-9]+,\})")
        for name, schema in SCHEMAS.items():
            for node in nodes(schema):
                kinds = types_of(node)
                if "string" in kinds and "enum" not in node and "const" not in node:
                    pattern = node.get("pattern")
                    self.assertIsNotNone(pattern, f"{name}: unbounded free string {node}")
                    stripped = re.sub(r"\[[^\]]*\]", "", pattern).replace("\\+", "").replace("\\*", "")
                    self.assertIsNone(unbounded.search(stripped), f"{name}: {pattern}")
                if "array" in kinds:
                    self.assertIn("maxItems", node, f"{name}: array without maxItems")
                    self.assertIn("items", node, name)
                if "integer" in kinds:
                    self.assertIn("maximum", node, f"{name}: integer without maximum")
                    self.assertIn("minimum", node, name)
                self.assertNotIn("number", kinds, f"{name}: floats are not part of this contract")

    def test_there_is_no_free_text_slot(self):
        """Every string is an enum, a const or a pattern; none is `{"type": "string"}` alone."""
        for name, schema in SCHEMAS.items():
            for node in nodes(schema):
                if "string" in types_of(node):
                    self.assertTrue(any(k in node for k in ("enum", "const", "pattern")), f"{name}: {node}")


class TestIdentifierModelAndClassification(unittest.TestCase):
    def test_shared_fields_equal_the_correlation_envelope(self):
        shared = ["tenant_id", "correlation_id", "causation_id", "trace_id", "span_id", "freshness", "redaction_state"]
        for name, schema in SCHEMAS.items():
            props = schema["properties"]
            for field in shared:
                if field in props:
                    for attr in ("pattern", "enum", "type"):
                        self.assertEqual(props[field].get(attr), ENVELOPE["properties"][field].get(attr), f"{name}.{field}.{attr}")
            for field in ("event_id", "observed_at", "source_timestamp", "schema_version"):
                self.assertEqual(props[field].get("pattern"), ENVELOPE["properties"][field].get("pattern"), f"{name}.{field}")
                self.assertEqual(props[field].get("enum"), ENVELOPE["properties"][field].get("enum"), f"{name}.{field}")
            self.assertEqual(props["evidence_ref"].get("pattern") if "evidence_ref" in props else None,
                             ENVELOPE["properties"]["evidence_ref"]["pattern"] if "evidence_ref" in props else None)

    def test_source_authority_is_a_subset_of_the_envelope_authorities(self):
        allowed = set(ENVELOPE["properties"]["source_authority"]["enum"])
        for name, schema in SCHEMAS.items():
            self.assertTrue(set(schema["properties"]["source_authority"]["enum"]) <= allowed, name)

    def test_classification_is_the_existing_ai_egress_vocabulary_and_never_widened(self):
        egress = set(EGRESS_REQUEST["properties"]["classification"]["enum"])
        self.assertEqual(egress, set(ENVELOPE["properties"]["classification"]["enum"]))
        for name, schema in SCHEMAS.items():
            enum = set(schema["properties"]["classification"]["enum"])
            self.assertTrue(enum <= egress, name)
            self.assertNotIn("RESTRICTED", enum, f"{name}: restricted material is rejected before a record exists")
            self.assertNotIn("SECURITY_TELEMETRY", enum, name)

    def test_security_telemetry_is_a_domain_tag_not_a_classification(self):
        for name, schema in SCHEMAS.items():
            self.assertEqual(schema["properties"]["data_domain"]["const"], "SECURITY_TELEMETRY", name)
            self.assertIn("data_domain", schema["required"], name)
        self.assertNotIn("SECURITY_TELEMETRY", EGRESS_REQUEST["properties"]["classification"]["enum"])

    def test_every_record_is_scoped_to_one_tenant_and_the_telemetry_ones_to_one_host(self):
        for name, schema in SCHEMAS.items():
            self.assertIn("tenant_id", schema["required"], name)
            if name != "reference-provenance":
                self.assertIn("host_id", schema["required"], name)
        self.assertNotIn("host_id", SCHEMAS["reference-provenance"]["properties"])

    def test_record_type_discriminators_are_unique_constants(self):
        seen = {}
        for name, schema in SCHEMAS.items():
            const = schema["properties"]["record_type"]["const"]
            self.assertNotIn(const, seen)
            seen[const] = name
        self.assertEqual(seen, {k: v for k, v in st.SCHEMA_BY_RECORD_TYPE.items()})

    def test_every_record_carries_provenance_timestamps_freshness_and_classification(self):
        for name, schema in SCHEMAS.items():
            for field in ("schema_version", "event_id", "source_authority", "correlation_id", "observed_at",
                          "source_timestamp", "freshness", "classification", "redaction_state"):
                self.assertIn(field, schema["required"], f"{name}: {field}")
        self.assertIn("collected_at", SCHEMAS["security-event"]["required"])
        self.assertEqual(SCHEMAS["security-event"]["properties"]["freshness"]["enum"], ["live", "stale", "unknown"])


class TestNoRawAddressNoDatabaseNoHttpContent(unittest.TestCase):
    PSEUDONYM = re.compile(SCHEMAS["security-event"]["properties"]["source"]["properties"]["pseudonym_id"]["pattern"])
    ROUTE = re.compile(
        SCHEMAS["security-event"]["properties"]["observation"]["oneOf"][5]["properties"]["route_template"]["pattern"])

    def test_the_only_source_identity_is_a_hex_pseudonym(self):
        for good in ("0123456789abcdef0123456789abcdef",):
            self.assertIsNotNone(self.PSEUDONYM.search(good))
        for bad in ("203.0.113.7", "2001:db8::7", "203.0.113.7/24", "tenant-a", "0123456789ABCDEF0123456789ABCDEF",
                    "0123456789abcdef", "0123456789abcdef0123456789abcdef0", f"{CANARY}"):
            self.assertIsNone(self.PSEUDONYM.search(bad), bad)

    def test_findings_use_the_same_pseudonym_object(self):
        self.assertEqual(SCHEMAS["security-finding"]["properties"]["source"], SCHEMAS["security-event"]["properties"]["source"])

    def test_route_template_accepts_templates_and_rejects_literal_paths_queries_and_sql(self):
        for good in ("/", "/api/v1/users/{id}", "/login", "/orders/{order_id}/items", "/a-b/c_d"):
            self.assertIsNotNone(self.ROUTE.search(good), good)
        for bad in ("/users/12345", "/login?next=/admin", "/search/' OR 1=1 --", "/Users/Admin", "/a/b#frag",
                    "/%2e%2e/etc", "login", "", "/a b", f"/x/{CANARY}", "/a/b/c/d/e/f/g/h/i", "/orders/{ID}"):
            self.assertIsNone(self.ROUTE.search(bad), bad)

    def test_http_observation_carries_only_the_allowlisted_http_attributes(self):
        http = SCHEMAS["security-event"]["properties"]["observation"]["oneOf"][5]
        self.assertEqual(set(http["properties"]),
                         {"kind", "method", "status", "route_category", "route_template", "duration_bucket", "request_count", "window_seconds"})
        self.assertNotIn("route_template", http["required"])

    def test_database_exposure_is_a_port_class_only_with_no_connection_fields(self):
        listener = SCHEMAS["security-event"]["properties"]["observation"]["oneOf"][4]
        self.assertEqual(set(listener["properties"]), {"kind", "protocol", "port", "bind_scope", "service_class"})
        self.assertIn("database", listener["properties"]["service_class"]["enum"])

    def test_reference_url_cannot_carry_a_query_fragment_userinfo_or_port(self):
        pattern = re.compile(SCHEMAS["reference-provenance"]["properties"]["publisher"]["properties"]["source_url"]["pattern"])
        self.assertIsNotNone(pattern.search("https://example.org/security/ssh-hardening"))
        for bad in ("https://example.org/doc?x=1", "https://example.org/doc#a", "http://example.org/doc",
                    "https://user@example.org/doc", "https://example.org:8443/doc", "https://exa mple.org/doc"):
            self.assertIsNone(pattern.search(bad), bad)

    def test_moving_revision_names_are_not_pins(self):
        pattern = re.compile(SCHEMAS["reference-provenance"]["properties"]["revision"]["pattern"])
        for good in ("2026.12.1", "v1.2.3", "a1b2c3d4e5f6"):
            self.assertIsNotNone(pattern.search(good), good)
        for bad in ("main", "master", "head", "latest", "HEAD"):
            self.assertIsNone(pattern.search(bad), bad)


class TestFindingAndRecommendationAreNotAuthority(unittest.TestCase):
    def test_a_finding_is_an_attempt_or_an_indicator_never_a_confirmation(self):
        self.assertEqual(SCHEMAS["security-finding"]["properties"]["finding_class"]["enum"], ["ATTEMPT", "INDICATOR"])

    def test_findings_and_recommendations_have_no_text_command_or_operation_field(self):
        for name in ("security-finding", "recommendation"):
            props = set(SCHEMAS[name]["properties"])
            for banned in ("title", "description", "narrative", "hypothesis", "summary", "command", "operation",
                           "operation_request", "payload", "prompt", "remediation"):
                self.assertNotIn(banned, props, name)

    def test_recommendation_is_advisory_and_needs_a_human(self):
        props = SCHEMAS["recommendation"]["properties"]
        self.assertIs(props["advisory_only"]["const"], True)
        self.assertIs(props["requires_human_approval"]["const"], True)
        self.assertEqual(set(props["status"]["enum"]), {"ADVISORY", "NEEDS_REVIEW", "INSUFFICIENT_EVIDENCE"})
        self.assertNotIn("operation", props["action_category"]["enum"])

    def test_evidence_and_finding_references_are_bounded_and_carry_scope(self):
        for name, key, limit in (("security-finding", "evidence_refs", 32), ("recommendation", "finding_refs", 16)):
            ref = SCHEMAS[name]["properties"][key]
            self.assertEqual(ref["maxItems"], limit)
            self.assertEqual(ref["minItems"], 1)
            self.assertEqual(ref["items"]["required"], ["event_id", "tenant_id", "host_id"])

    def test_integrity_keeps_unknown_distinct_from_changed_and_unchanged(self):
        integrity = SCHEMAS["security-finding"]["properties"]["integrity"]
        self.assertEqual(integrity["properties"]["comparison"]["enum"], ["unchanged", "changed", "unknown"])
        for field in ("comparison", "baseline_ref", "baseline_version", "source_id", "expires_at"):
            self.assertIn(field, integrity["required"])
        self.assertNotIn("integrity", SCHEMAS["security-finding"]["required"])


class TestPrivacyAndRetention(unittest.TestCase):
    def test_raw_content_is_never_retained(self):
        prop = SCHEMAS["privacy-evidence"]["properties"]["raw_content_retained"]
        self.assertIs(prop["const"], False)
        self.assertIn("raw_content_retained", SCHEMAS["privacy-evidence"]["required"])

    def test_retention_is_finite_and_bounded_with_no_unlimited_option(self):
        retention = SCHEMAS["privacy-evidence"]["properties"]["retention"]
        for field in ("max_age_seconds", "identifying_metadata_max_age_seconds"):
            prop = retention["properties"][field]
            self.assertEqual(prop["minimum"], 1)
            self.assertEqual(prop["maximum"], 31536000)
            self.assertNotIn("unlimited", json.dumps(prop))
        self.assertEqual(retention["properties"]["persisted"]["enum"], ["none", "local_bounded", "unknown"])

    def test_reject_counters_use_a_closed_reason_set(self):
        reasons = SCHEMAS["privacy-evidence"]["properties"]["rejected_by_reason"]
        self.assertEqual(set(reasons["properties"]),
                         {"unknown_key", "forbidden_content", "oversize", "timestamp_skew", "cardinality_overflow",
                          "unregistered_source", "schema_invalid", "tenant_mismatch"})
        self.assertEqual(set(reasons["required"]), set(reasons["properties"]))

    def test_egress_reason_codes_are_the_existing_pinned_vocabulary_not_a_new_one(self):
        self.assertEqual(len(egress_policy.REASON_CODES), 20)
        pattern = re.compile(SCHEMAS["privacy-evidence"]["properties"]["egress_reason_codes"]["items"]["pattern"])
        for code in egress_policy.REASON_CODES:
            self.assertIsNotNone(pattern.search(code), code)

    def test_no_telemetry_is_indexed_into_the_reference_corpus(self):
        props = SCHEMAS["reference-provenance"]["properties"]
        self.assertIs(props["contains_telemetry"]["const"], False)
        self.assertEqual(props["content_trust"]["const"], "untrusted_data")


class TestFixtures(unittest.TestCase):
    def test_every_schema_has_valid_invalid_and_semantic_fixtures(self):
        for name in NAMES:
            self.assertTrue(fixture_files(name, "valid"), name)
            self.assertTrue(fixture_files(name, "invalid"), name)
            self.assertTrue(fixture_files(name, "semantic-invalid"), name)

    def test_valid_fixtures_pass_the_schema_and_the_reference_checker(self):
        for name in NAMES:
            for path in fixture_files(name, "valid"):
                self.assertEqual(schema_mod.validate(load(path), SCHEMAS[name]), [], path.name)
                self.assertEqual(st.validate_record(load(path), now=NOW, max_age_seconds=MAX_AGE), [], path.name)

    def test_every_invalid_fixture_is_rejected_for_its_stated_reason(self):
        total = 0
        for name in NAMES:
            for path in fixture_files(name, "invalid"):
                total += 1
                reason = reason_of(path)
                errors = schema_mod.validate(load(path), SCHEMAS[name])
                self.assertTrue(errors, f"{path.name} validated")
                self.assertIn(reason, "; ".join(errors), path.name)
                # The reference checker must agree (fail closed) and name no extra success path.
                self.assertTrue(st.validate_record(load(path), now=NOW, max_age_seconds=MAX_AGE), path.name)
        self.assertGreaterEqual(total, 90)

    def test_in_oneof_failures_are_rejected_for_the_specific_branch_reason(self):
        """A oneOf failure reports only a generic message, so the specific cause is
        checked by validating the observation against the branch its `kind` selects."""
        checked = 0
        for path in fixture_files("security-event", "invalid"):
            detail_path = path.with_suffix("").with_suffix(".detail.txt")
            if not detail_path.is_file():
                continue
            checked += 1
            detail = detail_path.read_text(encoding="utf-8").strip()
            observation = load(path)["observation"]
            branches = [b for b in SCHEMAS["security-event"]["properties"]["observation"]["oneOf"]
                        if b["properties"]["kind"]["const"] == observation.get("kind")]
            if not branches:
                self.assertEqual(detail, "no observation branch", path.name)
                continue
            errors = schema_mod.validate(observation, branches[0])
            self.assertIn(detail, "; ".join(errors), path.name)
        self.assertGreaterEqual(checked, 8)

    def test_every_semantic_fixture_is_schema_valid_but_rejected_by_the_reference_checker(self):
        total = 0
        for name in NAMES:
            for path in fixture_files(name, "semantic-invalid"):
                total += 1
                record = load(path)
                self.assertEqual(schema_mod.validate(record, SCHEMAS[name]), [], f"{path.name} must be schema-valid")
                errors = st.validate_record(record, now=NOW, max_age_seconds=MAX_AGE)
                self.assertTrue(errors, f"{path.name} was accepted")
                self.assertIn(reason_of(path), "; ".join(errors), path.name)
        self.assertGreaterEqual(total, 20)

    def test_canary_text_appears_only_in_invalid_fixtures_and_never_looks_like_a_secret(self):
        for name in NAMES:
            for path in fixture_files(name, "valid"):
                self.assertNotIn("CANARY", path.read_text(encoding="utf-8"), path.name)
        for path in FIXTURES.rglob("*.json"):
            text = path.read_text(encoding="utf-8")
            for token in re.findall(r"CANARY[A-Z-]*", text):
                self.assertTrue(token.startswith("CANARY-NOT-A"), f"{path.name}: {token}")
            # no fixture contains a well-known secret value shape, a credential URL or a credential-like word
            self.assertIsNone(schema_mod._SECRET_VALUE_SHAPE_RE.search(text), path.name)
            self.assertNotRegex(text, r"(?i)(password|passwd|secret_key|api[_-]?key|bearer\s|://[^/\s\"]*:[^/\s\"@]*@)", path.name)

    def test_the_fixture_set_covers_every_acceptance_criterion(self):
        names = "\n".join(p.name for p in FIXTURES.rglob("*.json"))
        for needle in ("canary", "sql", "query-string", "auth-header", "unknown-key", "oversize", "mixed-tenant", "stale",
                       "command", "unknown-licence", "integrity-unknown", "integrity-unchanged-without-baseline",
                       "raw-ip", "cardinality-overflow"):
            self.assertIn(needle, names, needle)


class TestReferenceChecker(unittest.TestCase):
    def good_event(self):
        return load(fixture_files("security-event", "valid")[0])

    def check(self, record, **kw):
        return st.validate_record(record, now=kw.get("now", NOW), max_age_seconds=kw.get("max_age_seconds", MAX_AGE))

    def test_unknown_major_version_and_unknown_record_type_fail_closed(self):
        record = self.good_event()
        record["schema_version"] = "2.0.0"
        self.assertTrue(any("unsupported major version 2" in e for e in self.check(record)))
        record = self.good_event()
        record["record_type"] = "raw_log_tail"
        self.assertTrue(any("not a known security telemetry record type" in e for e in self.check(record)))
        self.assertTrue(self.check([]))
        self.assertTrue(self.check({}))

    def test_forbidden_names_are_reported_by_name_at_any_depth(self):
        record = self.good_event()
        record["observation"]["headers"] = {"x": "y"}
        errors = self.check(record)
        self.assertTrue(any("$.observation.headers: forbidden field" in e for e in errors), errors)

    def test_control_characters_are_rejected(self):
        record = self.good_event()
        # `$` in a pattern matches before a trailing newline, so the schema alone would accept this value;
        # the reference checker closes that gap.
        record["source_id"] = "host.listeners\n"
        self.assertTrue(any("control characters" in e for e in self.check(record)))

    def test_a_stale_record_that_says_stale_or_unknown_is_accepted(self):
        record = self.good_event()
        record.update({"observed_at": "2026-11-01T03:00:10Z", "source_timestamp": "2026-11-01T03:00:00Z",
                       "collected_at": "2026-11-01T03:00:05Z", "freshness": "stale"})
        self.assertEqual(self.check(record), [])
        record["freshness"] = "unknown"
        self.assertEqual(self.check(record), [])

    def test_a_record_from_the_future_is_rejected(self):
        record = self.good_event()
        record.update({"observed_at": "2026-12-09T09:00:00Z", "source_timestamp": "2026-12-09T09:00:00Z", "collected_at": "2026-12-09T09:00:00Z"})
        self.assertTrue(any("in the future" in e for e in self.check(record)))

    def test_skew_inside_the_limit_is_accepted(self):
        record = self.good_event()
        record["source_timestamp"] = "2026-12-09T03:05:00Z"  # observed_at is 03:00:10, within 300 s
        self.assertEqual(self.check(record), [])

    def test_naive_now_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            st.validate_record(self.good_event(), now=datetime.datetime(2026, 12, 9), max_age_seconds=MAX_AGE)

    def test_mixed_tenant_and_mixed_host_references_are_rejected(self):
        finding = load(fixture_files("security-finding", "valid")[0])
        finding["evidence_refs"].append(dict(finding["evidence_refs"][0], tenant_id="tenant-b"))
        self.assertTrue(any("mixed-tenant" in e for e in self.check(finding)))
        finding = load(fixture_files("security-finding", "valid")[0])
        finding["evidence_refs"].append(dict(finding["evidence_refs"][0], host_id="host-b"))
        self.assertTrue(any("one host only" in e for e in self.check(finding)))

    def test_status_ok_is_never_reported_with_unknown_isolation(self):
        posture = load(fixture_files("collector-posture", "valid")[0])
        self.assertEqual(self.check(posture), [])
        for key in ("database_client_reachable", "database_route_reachable", "database_file_readable", "container_runtime_socket_reachable"):
            for value in ("unknown", "reachable"):
                bad = json.loads(json.dumps(posture))
                bad["isolation"][key] = value
                self.assertTrue(any("'ok' is not allowed" in e for e in self.check(bad)), (key, value))

    def test_an_expired_integrity_result_is_unknown_not_unchanged(self):
        finding = load(fixture_files("security-finding", "valid")[3])
        self.assertEqual(finding["integrity"]["comparison"], "changed")
        self.assertEqual(self.check(finding), [])
        later = NOW + datetime.timedelta(days=2)
        finding.update({"freshness": "stale", "observed_at": "2026-12-09T03:00:10Z"})
        self.assertTrue(any("expired" in e for e in st.validate_record(finding, now=later, max_age_seconds=MAX_AGE)))

    def test_egress_codes_must_be_existing_reason_codes(self):
        evidence = load(fixture_files("privacy-evidence", "valid")[0])
        for code in sorted(egress_policy.REASON_CODES):
            evidence["egress_reason_codes"] = [code]
            self.assertEqual(self.check(evidence), [], code)

    def test_forbidden_name_list_includes_every_c1_key(self):
        self.assertTrue(C1_FORBIDDEN <= st.FORBIDDEN_FIELD_NAMES)

    def test_every_forbidden_name_is_rejected_when_added_to_a_valid_record(self):
        for name in sorted(st.FORBIDDEN_FIELD_NAMES):
            record = self.good_event()
            record[name] = "x"
            self.assertTrue(self.check(record), name)


if __name__ == "__main__":
    unittest.main()
