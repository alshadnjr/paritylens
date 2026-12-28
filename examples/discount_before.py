def discount(total, member=False):
    if member:
        return round(total * 0.9, 2)
    return total
