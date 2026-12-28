FREE_FROM = 500


def shipping(total):
    return 0 if total > FREE_FROM else 40


def refund(amount, paid):
    return min(amount, paid)


def average(scores):
    return sum(scores) / len(scores) if scores else 0
