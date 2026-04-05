from __future__ import annotations

from app.services.monitor import summarize_traffic


def test_summarize_traffic_prefers_inbounds():
    stats = {
        "users": {
            "u1": {"uplink": 100, "downlink": 200},
        },
        "inbounds": {
            "vless-reality": {"uplink": 300, "downlink": 700},
            "api": {"uplink": 0, "downlink": 0},
        },
        "outbounds": {},
    }

    summary = summarize_traffic(stats)

    assert summary["source"] == "inbounds"
    assert summary["uplink"] == 300
    assert summary["downlink"] == 700
    assert summary["total"] == 1000


def test_summarize_traffic_propagates_error():
    summary = summarize_traffic({"error": "stats query failed"})

    assert summary["source"] == "error"
    assert summary["error"] == "stats query failed"
    assert summary["total"] == 0
