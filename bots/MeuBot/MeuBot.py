import math
import random
from robocode_tank_royale.bot_api import Bot, Color
from robocode_tank_royale.bot_api.events import (
    ScannedBotEvent,
    HitWallEvent,
    BotDeathEvent,
    HitBotEvent,
)


class MeuBot(Bot):
    def __init__(self) -> None:
        super().__init__()
        self.move_dir = 1
        self.wall_margin = 70.0
        self.enemies = {}
        self.target_id = None
        self.last_target_scan = -10

    def run(self) -> None:
        # Reseta tudo a cada novo round
        self.enemies.clear()
        self.target_id = None
        self.last_target_scan = -10
        self.move_dir = 1

        # Visual Caçador Pesado (sem flash do radar)
        self.body_color = Color.from_rgb(25, 25, 30)
        self.turret_color = Color.from_rgb(220, 20, 20)
        self.radar_color = Color.from_rgb(255, 160, 0)
        self.bullet_color = Color.from_rgb(255, 50, 0)
        self.scan_color = Color.from_rgb(0, 0, 0)

        self.adjust_gun_for_body_turn = True
        self.adjust_radar_for_gun_turn = True
        self.adjust_radar_for_body_turn = True
        self.max_speed = 7.5  # Rápido para fechar distância e esquivar

        while self.running:
            # No Melee gira 360° sem parar; no 1x1 só gira se perder o alvo
            if (
                self.enemy_count > 1
                or self.target_id is None
                or (self.turn_number - self.last_target_scan > 3)
            ):
                self.set_turn_radar_left(45)

            if self._near_wall():
                angle_to_center = self.bearing_to(
                    self.arena_width / 2, self.arena_height / 2
                )
                self.set_turn_left(angle_to_center)
                self.set_forward(90)
            else:
                self.set_forward(60 * self.move_dir)

            self.go()

    def on_scanned_bot(self, e: ScannedBotEvent) -> None:
        bot_id = e.scanned_bot_id
        dist = self.distance_to(e.x, e.y)

        # Calcula taxa de curva e queda de energia do inimigo
        prev = self.enemies.get(bot_id)
        turn_rate = 0.0
        energy_drop = 0.0
        if prev is not None:
            dt = self.turn_number - prev["turn"]
            if 0 < dt <= 5:
                delta_dir = self.normalize_relative_angle(e.direction - prev["dir"])
                turn_rate = delta_dir / dt
            energy_drop = prev["energy"] - e.energy

        self.enemies[bot_id] = {
            "x": e.x,
            "y": e.y,
            "dist": dist,
            "dir": e.direction,
            "speed": e.speed,
            "energy": e.energy,
            "turn": self.turn_number,
        }

        # 1. SELEÇÃO DE ALVO (foca no mais próximo ou troca se achar alguém bem mais perto/fraco)
        if self.target_id is None or self.target_id not in self.enemies:
            self.target_id = bot_id
        elif bot_id != self.target_id:
            curr = self.enemies[self.target_id]
            # Troca de alvo se este estiver muito mais perto ou quase morrendo
            if dist < curr["dist"] - 100 or (e.energy < 20 and dist < 350):
                self.target_id = bot_id

        # Ignora outros inimigos enquanto estiver caçando o alvo principal
        if bot_id != self.target_id:
            return

        self.last_target_scan = self.turn_number

        # 2. RADAR LOCK apenas no 1x1 (no Melee deixa o radar girar 360°)
        if self.enemy_count == 1:
            radar_turn = self.radar_bearing_to(e.x, e.y)
            extra = 16.0 if radar_turn >= 0 else -16.0
            self.set_turn_radar_left(radar_turn + extra)

        # 3. MOVIMENTO CAÇADOR (espiral agressiva + ramming na finalização)
        if 0.1 <= energy_drop <= 3.0 and dist > 160:
            self.move_dir *= -1
        elif random.random() < 0.03:
            self.move_dir *= -1

        bearing = self.bearing_to(e.x, e.y)

        # Modo Finalização (Ramming): inimigo fraco e perto -> vai direto para cima
        if (e.energy < 22 and dist < 260) or dist < 90:
            self.max_speed = 8.0
            self.set_turn_left(bearing)
            self.set_forward(100)
        elif not self._near_wall():
            # Aproximação em espiral (60° em vez de 90° para encurtar distância)
            self.max_speed = 7.5
            approach_offset = 60.0 if self.move_dir == 1 else -60.0
            spiral_angle = self.normalize_relative_angle(bearing + approach_offset)
            self.set_turn_left(spiral_angle)
            self.set_forward(80 * self.move_dir)

        # 4. PODER DE FOGO MÁXIMO (prioriza potência 3.0)
        if dist < 280 or abs(e.speed) < 2.5:
            power = 3.0       # Dano máximo (16 pontos)
        elif dist < 450:
            power = 2.5       # Alto dano a média distância
        else:
            power = 2.0       # Pressão constante de longe

        # Economiza apenas se o inimigo já estiver no último tiro
        if e.energy < 16:
            power = min(power, max(0.5, (e.energy / 4.0) + 0.2))

        # Proteção para não se autodestruir sem energia
        if self.energy < 12:
            power = min(power, 1.0)
        power = min(power, max(0.1, self.energy - 0.5))

        # 5. MIRA CIRCULAR ITERATIVA
        bullet_speed = 20.0 - 3.0 * power
        pred_x, pred_y = e.x, e.y
        pred_dir = e.direction

        for tick in range(1, 60):
            pred_dir += turn_rate
            rad = math.radians(pred_dir)
            pred_x += e.speed * math.cos(rad)
            pred_y += e.speed * math.sin(rad)

            pred_x = max(18.0, min(self.arena_width - 18.0, pred_x))
            pred_y = max(18.0, min(self.arena_height - 18.0, pred_y))

            if math.hypot(pred_x - self.x, pred_y - self.y) <= tick * bullet_speed:
                break

        gun_turn = self.gun_bearing_to(pred_x, pred_y)
        self.set_turn_gun_left(gun_turn)

        # Atira com janela um pouco mais agressiva à queima-roupa
        aim_tolerance = 8.0 if dist < 160 else 4.5
        if abs(gun_turn) < aim_tolerance and self.gun_heat == 0 and self.energy > power:
            self.set_fire(power)

    def on_hit_bot(self, e: HitBotEvent) -> None:
        # Se trombar no inimigo, vira o canhão nele e dispara potência máxima
        gun_turn = self.gun_bearing_to(e.x, e.y)
        self.set_turn_gun_left(gun_turn)
        if abs(gun_turn) < 15 and self.gun_heat == 0 and self.energy > 3.5:
            self.set_fire(3.0)

    def on_bot_death(self, e: BotDeathEvent) -> None:
        # Remove inimigo morto da lista e libera o radar para buscar o próximo
        self.enemies.pop(e.victim_id, None)
        if self.target_id == e.victim_id:
            self.target_id = None

    def on_hit_wall(self, e: HitWallEvent) -> None:
        self.move_dir *= -1

    def _near_wall(self) -> bool:
        return (
            self.x < self.wall_margin
            or self.x > self.arena_width - self.wall_margin
            or self.y < self.wall_margin
            or self.y > self.arena_height - self.wall_margin
        )


if __name__ == "__main__":
    bot = MeuBot()
    bot.start()