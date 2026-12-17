"""The reference the robot CA records a filing under: honest on its face that nothing was filed.

The robot records the demo company's TDS statements, PF returns, ESI challans and MCA filings through each module's own door, since
those walk-throughs were retired on 16-12-2026 (POST-A-476). The reference is the walk-through's own
(`services.filing_demo.common.honest_reference`), written out here because the nightly job installs an HTTP client and nothing else,
so the robot may not import the app. A test holds the two to one spelling.
"""


def honest_reference(flow: str, seed: str) -> str:
    """`SIM-NOT-FILED-TDS-1a2b3c4d`: deliberately not shaped like any authority's reference."""
    return f"SIM-NOT-FILED-{flow.upper()}-{str(seed)[:8]}"
