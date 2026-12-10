from enum import StrEnum


class DocType(StrEnum):
    rhp = "rhp"
    exchange_filing = "exchange_filing"
    price_band_ad = "price_band_ad"
    rating_rationale = "rating_rationale"
    anchor_filing = "anchor_filing"
    investment_policy = "investment_policy"
    cme_summary = "cme_summary"
    market_snapshot = "market_snapshot"
    previous_note = "previous_note"
    template = "template"


class Confidentiality(StrEnum):
    public = "public"
    internal = "internal"
    confidential = "confidential"


class IssueProfile(StrEnum):
    mainboard = "mainboard"
    sme = "sme"


class LifecycleStage(StrEnum):
    pre_anchor = "pre_anchor"
    post_anchor = "post_anchor"
    bidding = "bidding"
    post_listing = "post_listing"


class ParseStatus(StrEnum):
    pending = "pending"
    parsing = "parsing"
    parsed = "parsed"
    failed = "failed"


class Role(StrEnum):
    analyst = "analyst"
    reviewer = "reviewer"
    approver = "approver"
    viewer = "viewer"


class Unit(StrEnum):
    INR_crore = "INR_crore"
    INR_per_share = "INR_per_share"
    shares = "shares"
    percent = "percent"
    ratio = "ratio"
    count = "count"
    date = "date"
    text = "text"
