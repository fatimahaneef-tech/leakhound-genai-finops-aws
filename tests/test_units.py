from leakhound import anomaly, approval, report, summarizer
from leakhound.models import Finding


def test_approval_link_round_trip():
    link = approval.make_link("https://x.test", "k", "abc", ttl_hours=1, now=1000)
    q = dict(p.split("=") for p in link.split("?")[1].split("&"))
    assert approval.verify("k", "abc", q["exp"], q["sig"], now=1001) == (True, "ok")
    assert approval.verify("k", "abc", q["exp"], q["sig"], now=1000 + 3601)[1] == "link expired"
    assert approval.verify("k", "xyz", q["exp"], q["sig"], now=1001)[1] == "bad signature"
    assert approval.verify("wrong", "abc", q["exp"], q["sig"], now=1001)[1] == "bad signature"
    assert approval.verify("k", "abc", "soon", q["sig"])[1] == "bad expiry"


def test_anomaly_spike_and_quiet_days():
    quiet = [(f"2026-12-{d:02d}", 400.0 + (d % 5)) for d in range(1, 21)]
    assert anomaly.detect(quiet) is None
    spike = anomaly.detect(quiet + [("2026-12-21", 690.0)])
    assert spike and spike["delta"] > 250 and spike["z"] >= 3
    assert anomaly.detect(quiet[:5]) is None
    assert anomaly.detect(quiet + [("2026-12-21", 405.0 + 6)]) is None  # small bump, under min_delta


def _findings():
    return [
        Finding("idle_eip", "us-east-1", "eipalloc-1", "Unused Elastic IP", "d", 3.65, 3.65, "release_address"),
        Finding("idle_instance", "us-east-1", "i-1", "Idle <b>box</b>", "d", 140.16, 70.08),
    ]


def test_summary_falls_back_when_bedrock_fails():
    class Broken:
        def converse(self, **_):
            raise RuntimeError("AccessDenied")

    t = {
        "findings": 2,
        "monthly_saving": 73.73,
        "yearly_saving": 884.76,
        "auto_fixable": 1,
        "by_kind": {"idle_instance": {"count": 1, "saving": 70.08}, "idle_eip": {"count": 1, "saving": 3.65}},
    }
    text, src = summarizer.summarize(t, _findings(), None, "some-model", Broken())
    assert src == "template" and "$73.73" in text


def test_summary_uses_bedrock_when_it_answers():
    class Ok:
        def converse(self, **kw):
            assert "Do not invent numbers" in kw["messages"][0]["content"][0]["text"]
            return {"output": {"message": {"content": [{"text": " AI summary "}]}}}

    text, src = summarizer.summarize({"findings": 0}, [], None, "m", Ok())
    assert (text, src) == ("AI summary", "bedrock")


def test_report_escapes_html_and_shows_totals():
    fs = [f.to_dict() for f in _findings()]
    result = {
        "run_id": "r1",
        "regions": ["us-east-1"],
        "findings": fs,
        "summary": "<script>x</script>",
        "errors": [],
        "totals": {"findings": 2, "monthly_saving": 73.73, "yearly_saving": 884.76, "auto_fixable": 1, "by_kind": {"idle_instance": {"count": 1, "saving": 70.08}}},
    }
    page = report.render_html(result, {fs[0]["finding_id"]: "https://x.test/approve?f=1"})
    assert "$73.73" in page and "<script>x" not in page and "Idle &lt;b&gt;box" in page and "Release IP" in page
