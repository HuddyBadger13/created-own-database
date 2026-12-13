"""Pokémon cards, used to show a full scan versus a hash index.

The engine is generic. This file only decides that a card has a name,
a type, and a power. The loop adds 1,000 filler cards so a scan has to
look at many rows, while an index lookup looks at one.

Run from anywhere:

    python examples/cards_demo.py
"""

import sys
from pathlib import Path

# src/ is the folder that contains the minidb package. Putting it on the
# path lets this example run before the package is installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from minidb.table import Table

if __name__ == "__main__":
    cards = Table("cards", ["name", "type", "power"])
    cards.insert({"name": "Pikachu", "type": "Electric", "power": 55})
    cards.insert({"name": "Raichu", "type": "Electric", "power": 90})
    cards.insert({"name": "Charmander", "type": "Fire", "power": 52})
    for number in range(1, 1001):
        cards.insert({"name": f"Magikarp #{number}", "type": "Water", "power": 10})
    print(len(cards.rows), "cards in the binder")

    strong = cards.select(where=lambda row: row["power"] > 50)
    print("Power over 50:", [row["name"] for row in strong], "| rows checked:", cards.checked)

    print(cards.explain("name"))
    print("  found", cards.find("name", "Charmander"), "| rows checked:", cards.checked)

    cards.create_index("name")
    print(cards.explain("name"))
    print("  found", cards.find("name", "Charmander"), "| rows checked:", cards.checked)

    cards.insert({"name": "Mew", "type": "Psychic", "power": 100})
    print("  found", cards.find("name", "Mew"), "| rows checked:", cards.checked)
    print("  found", cards.find("name", "Mewtwo"), "| rows checked:", cards.checked)
