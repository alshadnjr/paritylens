def discount(total, member=False):
    if total > 1000:
        total = total * 0.95
    if member:
        return round(total * 0.9, 2)
    return round(total, 2)
