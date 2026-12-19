import re


def period_order(period):
    years = re.findall(r"[0-9]+", period.catalog_years)
    if not years:
        return (True, 0, 0, period.name.casefold(), period.pk)
    start, end = sorted((int(years[0]), int(years[-1])))
    return (False, -start, -end, period.name.casefold(), period.pk)
