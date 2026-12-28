from dataclasses import dataclass


@dataclass
class Player:
    name: str
    points: int


class Team:
    def __init__(self, players: list[Player]):
        self.players = players

    def best(self):
        """The player with the most points. The first one wins a tie."""
        if not self.players:
            return None
        return max(self.players, key=lambda p: p.points)

    def names(self):
        return [p.name for p in self.players]
