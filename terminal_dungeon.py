from __future__ import annotations
import tkinter as tk
import random
from dataclasses import dataclass
from typing import List, Tuple, Optional, Dict

# ----------------------------
# Config (visual)
# ----------------------------
MAP_W, MAP_H = 64, 26

CELL = 24  # chunkier tiles
LOG_LINES = 18

ROOMS_MIN, ROOMS_MAX = 8, 14
ROOM_MIN, ROOM_MAX = 5, 12

FOV_RADIUS = 8
AGGRO_RANGE = 10  # monsters only act if visible or within this Manhattan range

WALL = "#"
FLOOR = "."
UNKNOWN = " "
STAIRS = ">"

PLAYER_G = "@"
GOBLIN_G = "g"
ORC_G = "o"

CHEST_G = "C"
CHEST_OPEN_G = "c"

# DMG-ish 4-tone palette (dark -> light)
DMG0 = "#0f380f"  # darkest
DMG1 = "#306230"
DMG2 = "#8bac0f"
DMG3 = "#9bbc0f"  # lightest


# ----------------------------
# Map gen
# ----------------------------
@dataclass
class Rect:
    x1: int; y1: int; x2: int; y2: int
    def center(self) -> Tuple[int, int]:
        return ((self.x1 + self.x2) // 2, (self.y1 + self.y2) // 2)
    def intersects(self, other: "Rect") -> bool:
        return not (self.x2 < other.x1 or self.x1 > other.x2 or self.y2 < other.y1 or self.y1 > other.y2)


def carve_room(grid: List[List[str]], r: Rect):
    for y in range(r.y1, r.y2 + 1):
        for x in range(r.x1, r.x2 + 1):
            grid[y][x] = FLOOR


def carve_h(grid: List[List[str]], x1: int, x2: int, y: int):
    for x in range(min(x1, x2), max(x1, x2) + 1):
        grid[y][x] = FLOOR


def carve_v(grid: List[List[str]], y1: int, y2: int, x: int):
    for y in range(min(y1, y2), max(y1, y2) + 1):
        grid[y][x] = FLOOR


def generate_dungeon(w: int, h: int) -> Tuple[List[List[str]], Tuple[int, int], Tuple[int, int]]:
    grid = [[WALL for _ in range(w)] for _ in range(h)]
    rooms: List[Rect] = []
    for _ in range(random.randint(ROOMS_MIN, ROOMS_MAX)):
        rw = random.randint(ROOM_MIN, ROOM_MAX)
        rh = random.randint(ROOM_MIN, ROOM_MAX)
        x = random.randint(1, w - rw - 2)
        y = random.randint(1, h - rh - 2)
        r = Rect(x, y, x + rw - 1, y + rh - 1)
        if any(r.intersects(o) for o in rooms):
            continue
        carve_room(grid, r)
        if rooms:
            (px, py) = rooms[-1].center()
            (nx, ny) = r.center()
            if random.random() < 0.5:
                carve_h(grid, px, nx, py)
                carve_v(grid, py, ny, nx)
            else:
                carve_v(grid, py, ny, px)
                carve_h(grid, px, nx, ny)
        rooms.append(r)

    start = rooms[0].center()
    stairs = rooms[-1].center()
    grid[stairs[1]][stairs[0]] = STAIRS
    return grid, start, stairs


# ----------------------------
# FOV
# ----------------------------
def bresenham(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    pts = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        pts.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return pts


def compute_fov(grid: List[List[str]], px: int, py: int, radius: int) -> List[List[bool]]:
    h = len(grid)
    w = len(grid[0])
    vis = [[False for _ in range(w)] for _ in range(h)]
    vis[py][px] = True
    r2 = radius * radius
    y0, y1 = max(0, py - radius), min(h, py + radius + 1)
    x0, x1 = max(0, px - radius), min(w, px + radius + 1)
    for y in range(y0, y1):
        for x in range(x0, x1):
            if (x - px) * (x - px) + (y - py) * (y - py) > r2:
                continue
            for lx, ly in bresenham(px, py, x, y):
                vis[ly][lx] = True
                if (lx, ly) != (px, py) and grid[ly][lx] == WALL:
                    break
    return vis


# ----------------------------
# Entities / Items / Chests
# ----------------------------
@dataclass
class Entity:
    x: int; y: int
    glyph: str; name: str
    hp: int; max_hp: int
    atk: int; defense: int

    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class Item:
    x: int; y: int
    glyph: str; name: str
    kind: str
    power: int

    def short(self) -> str:
        return self.name


@dataclass
class Chest:
    x: int; y: int
    opened: bool
    contents: Item


# ----------------------------
# Game State
# ----------------------------
class Game:
    def __init__(self):
        self.floor = 1
        self.grid, start, self.stairs = generate_dungeon(MAP_W, MAP_H)

        self.player = Entity(start[0], start[1], PLAYER_G, "You",
                             hp=22, max_hp=22, atk=4, defense=1)

        self.monsters: List[Entity] = []
        self.items: List[Item] = []
        self.chests: List[Chest] = []
        self.inv: List[Item] = []

        self.messages: List[str] = []
        self.explored = [[False for _ in range(MAP_W)] for _ in range(MAP_H)]
        self.loot_state = {'floor_potions': 0}

        self.spawn_floor(first=True)

    def log(self, msg: str):
        self.messages.append(msg)
        self.messages = self.messages[-LOG_LINES:]

    def is_walkable(self, x: int, y: int) -> bool:
        if x < 0 or y < 0 or x >= MAP_W or y >= MAP_H:
            return False
        return self.grid[y][x] in (FLOOR, STAIRS)

    def monster_at(self, x: int, y: int) -> Optional[Entity]:
        for m in self.monsters:
            if m.alive() and m.x == x and m.y == y:
                return m
        return None

    def item_at(self, x: int, y: int) -> Optional[Item]:
        for it in self.items:
            if it.x == x and it.y == y:
                return it
        return None

    def chest_at(self, x: int, y: int) -> Optional[Chest]:
        for c in self.chests:
            if c.x == x and c.y == y:
                return c
        return None

    def cleanup(self):
        self.monsters = [m for m in self.monsters if m.alive()]

    def find_open(self, min_dist: int) -> Tuple[int, int]:
        for _ in range(10000):
            x = random.randint(1, MAP_W - 2)
            y = random.randint(1, MAP_H - 2)
            if not self.is_walkable(x, y):
                continue
            if self.monster_at(x, y) or self.item_at(x, y) or self.chest_at(x, y):
                continue
            if (x - self.player.x) ** 2 + (y - self.player.y) ** 2 < min_dist * min_dist:
                continue
            return x, y
        return self.player.x + 1, self.player.y

    # ---- Loot ----
    def make_loot(self, x: int, y: int) -> Item:
        """
        More varied loot.
        - Cap potions per floor so you don't get spammed with tonics.
        - Mix in upgrades and simple tactical tools.
        """
        floor = self.floor

        heal = 7 + floor
        atk_up = 1 if floor < 7 else 2
        def_up = 1 if floor < 9 else 2
        heart_up = 2 if floor < 10 else 3

        knife_dmg = 4 + floor // 2
        smoke_range = 6

        potion_cap = 2 if floor == 1 else 3 if floor <= 3 else 4
        potions = self.loot_state.get('floor_potions', 0)

        weights = {
            "potion": 0.35 if floor <= 2 else 0.22,
            "atk":    0.20 if floor <= 2 else 0.22,
            "def":    0.20 if floor <= 2 else 0.22,
            "heart":  0.10 if floor <= 2 else 0.12,
            "knife":  0.10 if floor <= 2 else 0.14,
            "smoke":  0.05 if floor <= 2 else 0.08,
        }

        if potions >= potion_cap:
            weights["potion"] = 0.0

        total = sum(weights.values())
        r = random.random() * total
        acc = 0.0
        pick = "potion"
        for k, w in weights.items():
            acc += w
            if r <= acc:
                pick = k
                break

        if pick == "potion":
            self.loot_state['floor_potions'] = potions + 1
            return Item(x, y, "!", "Healing Tonic", "potion", power=heal)
        if pick == "atk":
            return Item(x, y, "↑", "Attack Chip", "boost_atk", power=atk_up)
        if pick == "def":
            return Item(x, y, "↟", "Defense Chip", "boost_def", power=def_up)
        if pick == "heart":
            return Item(x, y, "♥", "Heart Container", "boost_maxhp", power=heart_up)
        if pick == "knife":
            return Item(x, y, "†", "Throwing Knife", "damage", power=knife_dmg)
        return Item(x, y, "∴", "Smoke Bomb", "escape", power=smoke_range)

    def spawn_floor(self, first: bool = False):
        self.monsters.clear()
        self.items.clear()
        self.chests.clear()
        self.explored = [[False for _ in range(MAP_W)] for _ in range(MAP_H)]
        self.loot_state = {'floor_potions': 0}

        # Difficulty curve: start gentler, ramp steadily
        # monsters per floor: 4–6 on floor1, then +1 every ~2 floors
        base_min = 4 if self.floor == 1 else 5
        base_max = 6 if self.floor == 1 else 7
        extra = max(0, (self.floor - 1) // 2)
        count = random.randint(base_min, base_max) + extra

        # Monster stat scaling: small increments
        hp_boost = (self.floor - 1) // 2
        atk_boost = (self.floor - 1) // 3
        def_boost = (self.floor - 1) // 6

        for _ in range(count):
            x, y = self.find_open(min_dist=8 if self.floor <= 2 else 6)
            if random.random() < 0.72:
                base_hp, base_atk, base_def = 6, 2, 0
                hp = base_hp + hp_boost
                atk = base_atk + atk_boost
                df = base_def + def_boost
                self.monsters.append(Entity(x, y, GOBLIN_G, "Goblin", hp=hp, max_hp=hp, atk=atk, defense=df))
            else:
                base_hp, base_atk, base_def = 10, 3, 1
                hp = base_hp + hp_boost
                atk = base_atk + atk_boost
                df = base_def + def_boost
                self.monsters.append(Entity(x, y, ORC_G, "Orc", hp=hp, max_hp=hp, atk=atk, defense=df))

        # Loose items: a few
        for _ in range(random.randint(2, 4)):
            x, y = self.find_open(min_dist=4)
            self.items.append(self.make_loot(x, y))

        # Chests: main gearing mechanism, slightly more on early floors
        chest_count = random.randint(6, 8) if self.floor <= 2 else random.randint(5, 7)
        for _ in range(chest_count):
            x, y = self.find_open(min_dist=5)
            self.chests.append(Chest(x, y, opened=False, contents=self.make_loot(x, y)))

        if first:
            self.log("Terminal Dungeon — DMG mode.")
            self.log("Move: WASD/arrows | g pickup | o open chest | u use (1-9) | > descend | . wait | q quit")

    # ---- Combat ----
    def damage_roll(self, atk: int, defense: int) -> int:
        raw = random.randint(1, max(1, atk))
        mitigated = raw - random.randint(0, defense)
        return max(1, mitigated)

    def attack(self, attacker: Entity, defender: Entity):
        dmg = self.damage_roll(attacker.atk, defender.defense)
        defender.hp -= dmg
        if attacker is self.player:
            self.log(f"You hit {defender.name} for {dmg}. ({max(0, defender.hp)}/{defender.max_hp})")
        else:
            self.log(f"{attacker.name} hits you for {dmg}. ({max(0, self.player.hp)}/{self.player.max_hp})")
        if defender.hp <= 0:
            if defender is self.player:
                self.log("You die...")
            else:
                self.log(f"{defender.name} dies!")
                self.cleanup()

    def try_move_player(self, dx: int, dy: int) -> bool:
        nx, ny = self.player.x + dx, self.player.y + dy
        m = self.monster_at(nx, ny)
        if m:
            self.attack(self.player, m)
            return True
        if self.is_walkable(nx, ny):
            self.player.x, self.player.y = nx, ny
            return True
        self.log("Bump.")
        return False

    # ---- Interactions ----
    def pickup(self):
        it = self.item_at(self.player.x, self.player.y)
        if not it:
            self.log("Nothing here.")
            return
        self.items.remove(it)
        self.inv.append(it)
        self.log(f"Picked up: {it.name}")

    def open_chest(self):
        c = self.chest_at(self.player.x, self.player.y)
        if not c:
            self.log("No chest here.")
            return
        if c.opened:
            self.log("Chest is empty.")
            return
        c.opened = True
        drop = c.contents
        drop.x, drop.y = c.x, c.y
        self.items.append(drop)
        self.log(f"You open the chest... found: {drop.name}")

    def inventory_text(self) -> str:
        if not self.inv:
            return "(empty)"
        return ", ".join(f"{i+1}:{it.short()}" for i, it in enumerate(self.inv[:9]))

    def use_item_by_index(self, idx: int):
        if idx < 0 or idx >= len(self.inv):
            self.log("Invalid item.")
            return
        it = self.inv.pop(idx)

        if it.kind == "potion":
            healed = min(it.power, self.player.max_hp - self.player.hp)
            self.player.hp += healed
            self.log(f"{it.name}: +{healed} HP ({self.player.hp}/{self.player.max_hp})")

        elif it.kind == "boost_atk":
            self.player.atk += it.power
            self.log(f"{it.name}: ATK +{it.power} (ATK {self.player.atk})")

        elif it.kind == "boost_def":
            self.player.defense += it.power
            self.log(f"{it.name}: DEF +{it.power} (DEF {self.player.defense})")

        elif it.kind == "boost_maxhp":
            self.player.max_hp += it.power
            self.player.hp = min(self.player.max_hp, self.player.hp + it.power)
            self.log(f"{it.name}: MAX HP +{it.power} ({self.player.hp}/{self.player.max_hp})")

        elif it.kind == "damage":
            # Throwing Knife: hit nearest visible enemy within 6 tiles (Manhattan).
            vis = compute_fov(self.grid, self.player.x, self.player.y, FOV_RADIUS)
            target = None
            best = 10**9
            for m in self.monsters:
                if not m.alive():
                    continue
                if not vis[m.y][m.x]:
                    continue
                d = abs(m.x - self.player.x) + abs(m.y - self.player.y)
                if d <= 6 and d < best:
                    best = d
                    target = m
            if not target:
                self.log(f"{it.name}: no target in sight.")
                self.inv.insert(idx, it)  # refund
                return
            target.hp -= it.power
            self.log(f"{it.name}: hits {target.name} for {it.power}. ({max(0, target.hp)}/{target.max_hp})")
            if target.hp <= 0:
                self.log(f"{target.name} dies!")
                self.cleanup()

        elif it.kind == "escape":
            # Smoke Bomb: teleport to a random safe walkable tile within radius.
            radius = it.power
            options = []
            for dy in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    if abs(dx) + abs(dy) > radius:
                        continue
                    nx, ny = self.player.x + dx, self.player.y + dy
                    if not self.is_walkable(nx, ny):
                        continue
                    if self.monster_at(nx, ny) is not None:
                        continue
                    options.append((nx, ny))
            if not options:
                self.log(f"{it.name}: fizzles.")
                return
            nx, ny = random.choice(options)
            self.player.x, self.player.y = nx, ny
            self.log(f"{it.name}: you vanish into the haze.")

        else:
            self.log("Nothing happens.")

    def descend(self):
        if (self.player.x, self.player.y) != self.stairs:
            self.log("Not on stairs.")
            return
        self.floor += 1
        self.grid, start, self.stairs = generate_dungeon(MAP_W, MAP_H)
        self.player.x, self.player.y = start
        self.log(f"Descend -> floor {self.floor}")
        self.spawn_floor(first=False)

    def monster_turns(self, visible: List[List[bool]]):
        for m in self.monsters:
            if not m.alive():
                continue

            dist = abs(m.x - self.player.x) + abs(m.y - self.player.y)

            # Fairness: only act if near or visible
            if dist > AGGRO_RANGE and not visible[m.y][m.x]:
                continue

            dx = self.player.x - m.x
            dy = self.player.y - m.y

            if abs(dx) <= 1 and abs(dy) <= 1:
                self.attack(m, self.player)
                continue

            dist2 = dx * dx + dy * dy
            if dist2 <= 12 * 12:
                sx = 0 if dx == 0 else (1 if dx > 0 else -1)
                sy = 0 if dy == 0 else (1 if dy > 0 else -1)
                candidates = [(sx, 0), (0, sy), (sx, sy)]
                random.shuffle(candidates)
            else:
                candidates = [(random.choice([-1, 0, 1]), random.choice([-1, 0, 1]))]

            for sx, sy in candidates:
                if sx == 0 and sy == 0:
                    continue
                nx, ny = m.x + sx, m.y + sy
                if (nx, ny) == (self.player.x, self.player.y):
                    continue
                if not self.is_walkable(nx, ny):
                    continue
                if self.monster_at(nx, ny) is not None:
                    continue
                m.x, m.y = nx, ny
                break


# ----------------------------
# GUI
# ----------------------------
# ----------------------------
# GUI
# ----------------------------
class App:
    """
    Responsive DMG-style UI.

    Fixes:
    - Map stays centered and scales to available space (square tiles, preserved aspect ratio).
    - Right panel no longer steals the whole window (fixed-ish width).
    - Log is smaller; extra UI lives under the log.
    - No rebuild-in-redraw (prevents weird map artifacts).
    """
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Terminal Dungeon — DMG")
        self.root.configure(bg=DMG0)

        self.game = Game()
        self.awaiting_use_choice = False
        self.last_visible = [[False for _ in range(MAP_W)] for _ in range(MAP_H)]

        # Sane default size (won't span monitors)
        self.root.geometry("1100x720")
        self.root.minsize(900, 640)

        # Font: pick best available; scale with tile size
        self.font_name = self.pick_font(root)
        self.font_tile = (self.font_name, 14, "bold")
        self.font_ui = (self.font_name, 12, "bold")

        # ---- Layout: left (map+stats) + right (log + panel) ----
        outer = tk.Frame(root, bg=DMG0)
        outer.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        root.grid_rowconfigure(0, weight=1)
        root.grid_columnconfigure(0, weight=1)

        # Left takes all remaining space; right is a controlled width
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_columnconfigure(1, weight=0)

        # LEFT
        left = tk.Frame(outer, bg=DMG0)
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_rowconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=0)
        left.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(left, bg=DMG0, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")

        hud = tk.Frame(left, bg=DMG0)
        hud.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        hud.grid_columnconfigure(0, weight=1)

        self.stats_label = tk.Label(
            hud, text="", font=self.font_ui, bg=DMG0, fg=DMG3,
            justify="left", anchor="w"
        )
        self.stats_label.grid(row=0, column=0, sticky="ew")

        # Keep under-map UI compact; detailed UI goes right panel now
        self.quick_label = tk.Label(
            hud, text="", font=(self.font_name, 11, "bold"), bg=DMG0, fg=DMG2,
            justify="left", anchor="w"
        )
        self.quick_label.grid(row=1, column=0, sticky="ew", pady=(2, 0))

        # RIGHT (fixed-ish width so it doesn't crush map)
        right = tk.Frame(outer, bg=DMG0, width=380)
        right.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        right.grid_propagate(False)  # honor width=380
        right.grid_rowconfigure(0, weight=1)  # log grows
        right.grid_rowconfigure(1, weight=0)  # bottom panel fixed
        right.grid_columnconfigure(0, weight=1)

        # Log (smaller-ish by default; still expands vertically)
        self.logbox = tk.Text(
            right,
            font=(self.font_name, 11, "bold"),
            bg=DMG1, fg=DMG3, wrap="word",
            borderwidth=0, highlightthickness=0
        )
        self.logbox.grid(row=0, column=0, sticky="nsew")
        self.logbox.configure(state="disabled")

        # Bottom panel under log: inventory + visible enemies + help
        panel = tk.Frame(right, bg=DMG0)
        panel.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        panel.grid_columnconfigure(0, weight=1)

        self.inv_label = tk.Label(
            panel, text="", font=(self.font_name, 11, "bold"), bg=DMG0, fg=DMG2,
            justify="left", anchor="w", wraplength=360
        )
        self.inv_label.grid(row=0, column=0, sticky="ew")

        self.enemies_label = tk.Label(
            panel, text="", font=(self.font_name, 11, "bold"), bg=DMG0, fg=DMG2,
            justify="left", anchor="w", wraplength=360
        )
        self.enemies_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        self.help = tk.Label(
            panel,
            text="WASD/Arrows | . wait | g pickup | o open | u use(1-9) | > down | q quit",
            font=(self.font_name, 10, "bold"),
            bg=DMG0, fg=DMG2, justify="left", anchor="w", wraplength=360
        )
        self.help.grid(row=2, column=0, sticky="ew", pady=(6, 0))

        # ---- Map drawing state ----
        self.cell = 16
        self.map_px_w = MAP_W * self.cell
        self.map_px_h = MAP_H * self.cell
        self.map_off_x = 0
        self.map_off_y = 0

        self.cell_rect_ids: List[List[int]] = []
        self.cell_text_ids: List[List[int]] = []

        root.bind("<KeyPress>", self.on_key)
        self.canvas.bind("<Configure>", self.on_canvas_resize)

        # Initial build/draw
        self.recompute_layout_and_rebuild()
        self.redraw()

    def pick_font(self, root: tk.Tk) -> str:
        try:
            from tkinter import font as tkfont
            available = set(tkfont.families(root))
        except Exception:
            available = set()

        candidates = [
            "Press Start 2P",
            "Fixedsys",
            "Terminal",
            "Small Fonts",
            "MS Gothic",
            "Lucida Console",
            "Consolas",
            "Courier New",
            "Courier",
        ]
        for f in candidates:
            if f in available:
                return f
        return "Consolas"

    # ---------- Resize / rebuild ----------
    def on_canvas_resize(self, _event):
        # Recompute + rebuild only if needed
        self.recompute_layout_and_rebuild()
        self.redraw()

    def recompute_layout_and_rebuild(self):
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())

        new_cell = int(min(cw / MAP_W, ch / MAP_H))
        new_cell = max(8, new_cell)

        # Centered offsets for current cell size
        new_map_px_w = MAP_W * new_cell
        new_map_px_h = MAP_H * new_cell
        new_off_x = max(0, (cw - new_map_px_w) // 2)
        new_off_y = max(0, (ch - new_map_px_h) // 2)

        # Only rebuild if something meaningful changed
        if (new_cell, new_off_x, new_off_y) != (self.cell, self.map_off_x, self.map_off_y):
            self.cell = new_cell
            self.map_px_w = new_map_px_w
            self.map_px_h = new_map_px_h
            self.map_off_x = new_off_x
            self.map_off_y = new_off_y

            # Scale fonts with cell size
            tile_font_size = max(10, min(22, int(self.cell * 0.62)))
            ui_font_size = max(10, min(16, int(self.cell * 0.50)))
            self.font_tile = (self.font_name, tile_font_size, "bold")
            self.font_ui = (self.font_name, ui_font_size, "bold")
            self.stats_label.configure(font=self.font_ui)

            self.rebuild_map_items()

        # Keep right panel wrap in sync with its current width
        rp = max(260, self.logbox.winfo_width())
        self.inv_label.configure(wraplength=rp - 20)
        self.enemies_label.configure(wraplength=rp - 20)
        self.help.configure(wraplength=rp - 20)

    def rebuild_map_items(self):
        self.canvas.delete("all")
        self.cell_rect_ids = [[0 for _ in range(MAP_W)] for _ in range(MAP_H)]
        self.cell_text_ids = [[0 for _ in range(MAP_W)] for _ in range(MAP_H)]

        for y in range(MAP_H):
            for x in range(MAP_W):
                x0 = self.map_off_x + x * self.cell
                y0 = self.map_off_y + y * self.cell
                rid = self.canvas.create_rectangle(
                    x0, y0, x0 + self.cell, y0 + self.cell,
                    outline="", fill=DMG0
                )
                tid = self.canvas.create_text(
                    x0 + self.cell // 2, y0 + self.cell // 2,
                    text=" ", fill=DMG3, font=self.font_tile
                )
                self.cell_rect_ids[y][x] = rid
                self.cell_text_ids[y][x] = tid

    # ---------- Rendering ----------
    def tile_colors(self, explored: bool, visible: bool, tile: str) -> Tuple[str, str]:
        if not explored:
            return (DMG0, DMG0)
        if not visible:
            return (DMG0, DMG1)
        if tile == WALL:
            return (DMG1, DMG0)
        return (DMG0, DMG3)

    def redraw(self):
        g = self.game
        vis = compute_fov(g.grid, g.player.x, g.player.y, FOV_RADIUS)
        self.last_visible = vis

        for y in range(MAP_H):
            for x in range(MAP_W):
                if vis[y][x]:
                    g.explored[y][x] = True

        monster_pos: Dict[Tuple[int, int], Entity] = {(m.x, m.y): m for m in g.monsters if m.alive()}
        item_pos: Dict[Tuple[int, int], Item] = {(it.x, it.y): it for it in g.items}
        chest_pos: Dict[Tuple[int, int], Chest] = {(c.x, c.y): c for c in g.chests}

        wall_ch = "█"

        for y in range(MAP_H):
            for x in range(MAP_W):
                explored = g.explored[y][x]
                visible = vis[y][x]

                if not explored:
                    ch = UNKNOWN
                    bg, fg = (DMG0, DMG0)
                else:
                    base = g.grid[y][x]
                    if visible:
                        if (x, y) == (g.player.x, g.player.y):
                            ch = PLAYER_G
                            bg, fg = (DMG0, DMG3)
                        elif (x, y) in monster_pos:
                            ch = monster_pos[(x, y)].glyph
                            bg, fg = (DMG0, DMG3)
                        elif (x, y) in item_pos:
                            ch = item_pos[(x, y)].glyph
                            bg, fg = (DMG0, DMG2)
                        elif (x, y) in chest_pos:
                            c = chest_pos[(x, y)]
                            ch = CHEST_OPEN_G if c.opened else CHEST_G
                            bg, fg = (DMG0, DMG2 if not c.opened else DMG1)
                        else:
                            ch = wall_ch if base == WALL else base
                            bg, fg = self.tile_colors(explored, visible, base)
                    else:
                        ch = wall_ch if base == WALL else base
                        bg, fg = self.tile_colors(explored, visible, base)

                self.canvas.itemconfig(self.cell_rect_ids[y][x], fill=bg)
                self.canvas.itemconfig(self.cell_text_ids[y][x], text=ch, fill=fg, font=self.font_tile)

        hint = " (on stairs: >)" if (g.player.x, g.player.y) == g.stairs else ""
        self.stats_label.config(
            text=f"HP {g.player.hp}/{g.player.max_hp} | ATK {g.player.atk} | DEF {g.player.defense} | Floor {g.floor}{hint}"
        )

        # Quick under-map line: inventory count + action prompt
        if self.awaiting_use_choice:
            quick = "Use: press 1–9."
        else:
            quick = "Tip: open chests early (o), grab items (g)."
        self.quick_label.config(text=f"Inv {len(g.inv)} | {quick}")

        # Inventory line (right panel)
        inv_hint = f"Inventory ({len(g.inv)}): {g.inventory_text()}"
        if self.awaiting_use_choice:
            inv_hint = "Use: press 1–9. " + inv_hint
        self.inv_label.config(text=inv_hint)

        # Visible enemies line (right panel)
        visible_enemies = []
        for m in g.monsters:
            if not m.alive():
                continue
            if vis[m.y][m.x]:
                d = abs(m.x - g.player.x) + abs(m.y - g.player.y)
                visible_enemies.append((d, m))
        visible_enemies.sort(key=lambda t: t[0])

        if not visible_enemies:
            self.enemies_label.config(text="Visible enemies: (none)")
        else:
            parts = []
            for d, m in visible_enemies[:8]:
                parts.append(f"{m.name} {m.hp}/{m.max_hp} A{m.atk} D{m.defense} d{d}")
            self.enemies_label.config(text="Visible enemies:\n" + " | ".join(parts))

        # Log
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        for line in g.messages[-LOG_LINES:]:
            self.logbox.insert("end", line + "\n")
        self.logbox.configure(state="disabled")

    # ---------- Input / turns ----------
    def end_turn_if_needed(self, took_turn: bool):
        if took_turn:
            self.game.monster_turns(self.last_visible)
            if self.game.player.hp <= 0:
                self.game.log("GAME OVER. Press q.")
        self.redraw()

    def on_key(self, e):
        g = self.game
        key = e.keysym.lower()

        if key == "q":
            self.root.destroy()
            return
        if g.player.hp <= 0:
            return

        # Use modal
        if self.awaiting_use_choice:
            if key in [str(i) for i in range(1, 10)]:
                g.use_item_by_index(int(key) - 1)
            else:
                g.log("Use cancelled.")
            self.awaiting_use_choice = False
            self.redraw()
            return

        took_turn = False

        if key in ("w", "up"):
            took_turn = g.try_move_player(0, -1)
        elif key in ("s", "down"):
            took_turn = g.try_move_player(0, 1)
        elif key in ("a", "left"):
            took_turn = g.try_move_player(-1, 0)
        elif key in ("d", "right"):
            took_turn = g.try_move_player(1, 0)
        elif key in ("period", "space"):
            g.log("You wait.")
            took_turn = True
        elif key == "g":
            g.pickup()
        elif key == "o":
            g.open_chest()
        elif key == "u":
            if not g.inv:
                g.log("You have nothing to use.")
            else:
                g.log("Use which? Press 1–9.")
                self.awaiting_use_choice = True
        elif e.char == ">":
            g.descend()

        self.end_turn_if_needed(took_turn)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
