"""From what turnover a person must register under GST, as the texts held say it (POST-C-024).

The Act's own limit is section 22(1): Rs 20 lakh of aggregate turnover in the financial year, and Rs 10 lakh for a person who supplies from
a "special category State". Explanation (iii) to the section takes that list from article 279A(4)(g) of the Constitution and leaves seven of
its eleven States out. Notification 10/2019-Central Tax, as amended to 13-07-2022, excuses a person who supplies goods ONLY up to Rs 40 lakh,
except in ten States, for certain goods, and for anyone section 24 makes register whatever the turnover. Notification 65/2017-Central Tax,
as amended by 06/2019, excuses a supplier of services through an e-commerce operator up to the section's own two limits.

NOT READ, and said wherever these are stated: whether a notification under the second proviso has raised the Rs 10 lakh of a State, and any
change after the dates below. Nothing here decides whether a client must register; it states the limits and where they stand.
"""
from __future__ import annotations

LAKH_PAISE = 1_00_000_00

#: Section 22(1), and its first proviso.
LIMIT_PAISE = 20 * LAKH_PAISE
SPECIAL_CATEGORY_LIMIT_PAISE = 10 * LAKH_PAISE
#: Article 279A(4)(g), as on 10-09-2026.
ARTICLE_279A_STATES = ("Arunachal Pradesh", "Assam", "Jammu and Kashmir", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Sikkim", "Tripura",
                       "Himachal Pradesh", "Uttarakhand")
#: Explanation (iii) to section 22 leaves these out, since 1-2-2019 (Jammu and Kashmir since 8-7-2017).
LEFT_OUT_BY_SECTION_22 = ("Jammu and Kashmir", "Arunachal Pradesh", "Assam", "Himachal Pradesh", "Meghalaya", "Sikkim", "Uttarakhand")
SPECIAL_CATEGORY_STATES = tuple(s for s in ARTICLE_279A_STATES if s not in LEFT_OUT_BY_SECTION_22)

#: Notification 10/2019-Central Tax: goods only.
GOODS_ONLY_LIMIT_PAISE = 40 * LAKH_PAISE
#: Its exception (c): a person making intra-State supplies in these has the section's own limit.
GOODS_ONLY_NOT_IN = ("Arunachal Pradesh", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Puducherry", "Sikkim", "Telangana", "Tripura",
                     "Uttarakhand")
#: Its exception (b), the Table as it stands after 03/2022 and 15/2022.
GOODS_ONLY_NOT_FOR = ("ice cream and other edible ice", "pan masala", "tobacco and its substitutes", "fly ash bricks, aggregates and blocks",
                      "bricks of fossil meals", "building bricks", "earthen or roofing tiles")

SOURCES = "CGST Act section 22(1) and Notification 10/2019-Central Tax as amended to 13-07-2022"
NOT_CHECKED = ("Whether a State has had its Rs 10 lakh raised under the second proviso to section 22(1), and any change after those dates, "
               "has not been checked.")
