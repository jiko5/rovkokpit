import socket
import urllib.request
import io
import os
import json
import struct
import threading
import time
from datetime import datetime
from kivy.app import App
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.core.image import Image as CoreImage
from kivy.clock import Clock
from kivy.core.window import Window

PORT_UDP = 5005

class JednoduchyMjpegAvi:
    """Lehký zapisovač MJPEG videa bez potřeby externích knihoven na Androidu."""
    def __init__(self, cesta_souboru, sirka=800, vyska=600, fps=20):
        self.f = open(cesta_souboru, "wb")
        self.sirka = sirka
        self.vyska = vyska
        self.fps = fps
        self.pocet_snimku = 0
        self.indexy = []
        self._zapis_hlavicku()

    def _zapis_hlavicku(self):
        # Rezervujeme 240 bajtů pro AVI + LIST hdrl + LIST movi hlavičku
        self.f.write(b'\x00' * 240)
        self.movi_start = self.f.tell()

    def pridej_snimek(self, jpeg_bytes):
        if len(jpeg_bytes) % 2 == 1:
            jpeg_bytes += b'\x00'
        velikost = len(jpeg_bytes)
        offset = self.f.tell() - self.movi_start + 4
        self.f.write(b'00dc' + struct.pack('<I', velikost))
        self.f.write(jpeg_bytes)
        self.indexy.append((offset, velikost))
        self.pocet_snimku += 1

    def zavri(self):
        konec_movi = self.f.tell()
        velikost_movi = konec_movi - self.movi_start + 4
        # Zápis idx1 indexu na konec souboru
        self.f.write(b'idx1' + struct.pack('<I', len(self.indexy) * 16))
        for offset, velikost in self.indexy:
            self.f.write(b'00dc' + struct.pack('<III', 0x10, offset, velikost))
        konec_souboru = self.f.tell()

        # Doplnění skutečných velikostí a rozměrů do začátku souboru
        self.f.seek(0)
        us_per_frame = int(1000000 / max(1, self.fps))
        avih = struct.pack('<IIIIIIIIIIIIII',
            us_per_frame, 1000000, 0, 0x10, self.pocet_snimku, 0, 1, 200000,
            self.sirka, self.vyska, 0, 0, 0, 0)
        strh = struct.pack('<4s4sIHHIIIIIIIIhhhh',
            b'vids', b'MJPG', 0, 0, 0, 0, 1, self.fps, 0, self.pocet_snimku,
            200000, 0, 0, 0, 0, self.sirka, self.vyska)
        strf = struct.pack('<IIIHH4sIIIII',
            40, self.sirka, self.vyska, 1, 24, b'MJPG', self.sirka * self.vyska * 3, 0, 0, 0, 0)

        strl = b'LIST' + struct.pack('<I', 4 + 8 + len(strh) + 8 + len(strf)) + b'strl' + \
               b'strh' + struct.pack('<I', len(strh)) + strh + \
               b'strf' + struct.pack('<I', len(strf)) + strf
        hdrl = b'LIST' + struct.pack('<I', 4 + 8 + len(avih) + len(strl)) + b'hdrl' + \
               b'avih' + struct.pack('<I', len(avih)) + avih + strl
        hlavicka = b'RIFF' + struct.pack('<I', konec_souboru - 8) + b'AVI ' + hdrl + \
                   b'LIST' + struct.pack('<I', velikost_movi) + b'movi'
        self.f.write(hlavicka.ljust(240, b'\x00'))
        self.f.close()


class DronKokpitLayout(FloatLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.config_soubor = os.path.join(App.get_running_app().user_data_dir, "ip_config.json")
        self.ip_dronu = self.nacti_ip()
        self.url_video = f"http://{self.ip_dronu}:8080/stream.mjpg"
        
        self.video_obraz = Image(allow_stretch=True, keep_ratio=True, size_hint=(1, 1))
        self.add_widget(self.video_obraz)
        
        # Pravý horní ovládací sloupec (IP adresa + Foto + Video)
        pravy_panel = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            size=(260, 130),
            pos_hint={'right': 0.99, 'top': 0.99},
            spacing=6
        )

        # 1. Řádek: Změna IP
        panel_ip = BoxLayout(orientation='horizontal', size_hint_y=None, height=38, spacing=5)
        self.ip_input = TextInput(
            text=self.ip_dronu,
            multiline=False,
            font_size='15sp',
            background_color=(0.15, 0.15, 0.15, 0.75),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(1, 1, 1, 1)
        )
        btn_ulozit = Button(
            text="ULOŽIT IP",
            size_hint_x=0.45,
            font_size='13sp',
            background_color=(0.1, 0.5, 0.8, 0.85)
        )
        btn_ulozit.bind(on_press=self.uloz_a_prepoj_ip)
        panel_ip.add_widget(self.ip_input)
        panel_ip.add_widget(btn_ulozit)

        # 2. Řádek: Tlačítka FOTO a REC
        panel_media = BoxLayout(orientation='horizontal', size_hint_y=None, height=44, spacing=6)
        self.btn_foto = Button(
            text="FOTO",
            font_size='15sp',
            bold=True,
            background_color=(0.2, 0.6, 0.3, 0.85)
        )
        self.btn_foto.bind(on_press=self.vyfot_snimek)

        self.btn_rec = Button(
            text="REC VIDEO",
            font_size='15sp',
            bold=True,
            background_color=(0.25, 0.25, 0.25, 0.85)
        )
        self.btn_rec.bind(on_press=self.prepni_nahravani)
        panel_media.add_widget(self.btn_foto)
        panel_media.add_widget(self.btn_rec)

        # 3. Řádek: Stavová hláška (uloženo / nahrávám)
        self.stav_media = Label(
            text="",
            size_hint_y=None,
            height=28,
            font_size='14sp',
            color=(0.3, 1, 0.4, 1)
        )

        pravy_panel.add_widget(panel_ip)
        pravy_panel.add_widget(panel_media)
        pravy_panel.add_widget(self.stav_media)
        self.add_widget(pravy_panel)
        
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.posledni_jpeg = None
        self.aktualni_snimek_bytes = None
        self.bezi = True
        self.restart_videa = False
        self.nahravac = None
        self.zamek_zapisu = threading.Lock()
        
        self.jizda = 0.0
        self.zataceni = 0.0
        self.vertikal = 0.0
        self.povel_kamera = 0
        self.povel_reset = 0
        self.povel_prepnuti = 0
        self.btn_plus = False
        self.btn_minus = False

        threading.Thread(target=self.vlakno_videa, daemon=True).start()
        Clock.schedule_interval(self.aktualizuj_obrazovku, 1.0 / 35.0)
        Clock.schedule_interval(self.odesli_povely_dronu, 0.04)

        Window.bind(on_keyboard=self.stisk_klavesy)
        Window.bind(on_joy_axis=self.pohyb_osy)
        Window.bind(on_joy_button_down=self.tlacitko_dolu)
        Window.bind(on_joy_button_up=self.tlacitko_nahoru)

    def slozka_medii(self):
        # Ukládá přímo do sdílené složky Pictures/ROV_Kokpit v tabletu
        cesta = "/sdcard/Pictures/ROV_Kokpit"
        try:
            os.makedirs(cesta, exist_ok=True)
            return cesta
        except:
            fallback = os.path.join(App.get_running_app().user_data_dir, "media")
            os.makedirs(fallback, exist_ok=True)
            return fallback

    def zobraz_zpravu(self, text, barva=(0.3, 1, 0.4, 1)):
        self.stav_media.text = text
        self.stav_media.color = barva
        Clock.unschedule(self.smaz_zpravu)
        if not self.nahravac:
            Clock.schedule_once(self.smaz_zpravu, 3.0)

    def smaz_zpravu(self, dt):
        if not self.nahravac:
            self.stav_media.text = ""

    def vyfot_snimek(self, instance):
        if not self.aktualni_snimek_bytes:
            self.zobraz_zpravu("Čekám na obraz z kamery...", (1, 0.4, 0.4, 1))
            return
        try:
            cas = datetime.now().strftime("%Y%m%d_%H%M%S")
            soubor = os.path.join(self.slozka_medii(), f"ROV_{cas}.jpg")
            with open(soubor, "wb") as f:
                f.write(self.aktualni_snimek_bytes)
            self.zobraz_zpravu(f"Foto uloženo: ROV_{cas}.jpg")
        except Exception as e:
            self.zobraz_zpravu("Chyba ukládání fota!", (1, 0.3, 0.3, 1))

    def prepni_nahravani(self, instance):
        with self.zamek_zapisu:
            if self.nahravac is None:
                if not self.aktualni_snimek_bytes:
                    self.zobraz_zpravu("Čekám na obraz z kamery...", (1, 0.4, 0.4, 1))
                    return
                try:
                    cas = datetime.now().strftime("%Y%m%d_%H%M%S")
                    self.nazev_videa = f"ROV_{cas}.avi"
                    soubor = os.path.join(self.slozka_medii(), self.nazev_videa)
                    self.nahravac = JednoduchyMjpegAvi(soubor, 800, 600, 20)
                    self.btn_rec.text = "STOP REC"
                    self.btn_rec.background_color = (0.85, 0.15, 0.15, 0.95)
                    self.stav_media.text = f"NAHRÁVÁM: {self.nazev_videa}"
                    self.stav_media.color = (1, 0.3, 0.3, 1)
                except:
                    self.zobraz_zpravu("Chyba startu videa!", (1, 0.3, 0.3, 1))
            else:
                try:
                    self.nahravac.zavri()
                except:
                    pass
                self.nahravac = None
                self.btn_rec.text = "REC VIDEO"
                self.btn_rec.background_color = (0.25, 0.25, 0.25, 0.85)
                self.zobraz_zpravu(f"Video uloženo: {self.nazev_videa}")

    def nacti_ip(self):
        try:
            if os.path.exists(self.config_soubor):
                with open(self.config_soubor, "r") as f:
                    return json.load(f).get("ip", "192.168.0.150")
        except:
            pass
        return "192.168.0.150"

    def uloz_a_prepoj_ip(self, instance):
        nova_ip = self.ip_input.text.strip()
        if nova_ip:
            self.ip_dronu = nova_ip
            self.url_video = f"http://{self.ip_dronu}:8080/stream.mjpg"
            self.restart_videa = True
            self.ip_input.focus = False
            try:
                with open(self.config_soubor, "w") as f:
                    json.dump({"ip": self.ip_dronu}, f)
