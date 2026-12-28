FREE_FROM = 500


def shipping(total):
    return 0 if total >= FREE_FROM else 40


def refund(amount, paid):
    if amount > paid:
        raise ValueError("Refund is larger than the payment")
    return amount


def average(scores):
    total = 0
    for score in scores:
        total += score
    return total / len(scores) if scores else 0
