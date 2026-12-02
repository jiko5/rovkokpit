import socket
import urllib.request
import io
import threading
import time
from kivy.app import App
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.core.image import Image as CoreImage
from kivy.clock import Clock
from kivy.core.window import Window

# === SÍŤOVÉ NASTAVENÍ DRONU ===
IP_DRONU = "192.168.0.101"
PORT_UDP = 5005
URL_VIDEO = f"http://{IP_DRONU}:8080/stream.mjpg"

class DronKokpitLayout(FloatLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        
        self.video_obraz = Image(allow_stretch=True, keep_ratio=True, size_hint=(1, 1))
        self.add_widget(self.video_obraz)
        
        # Diagnostický popisek v pravém horním rohu pro kontrolu tlačítek/os
        self.debug_label = Label(
            text="Ovladač připraven",
            size_hint=(None, None),
            size=(320, 40),
            pos_hint={'right': 0.98, 'top': 0.98},
            color=(1, 1, 0, 0.85),
            font_size='14sp'
        )
        self.add_widget(self.debug_label)
        
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.posledni_jpeg = None
        self.bezi = True
        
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

    def vlakno_videa(self):
        while self.bezi:
            try:
                stream = urllib.request.urlopen(URL_VIDEO, timeout=5)
                buffer = bytearray()
                while self.bezi:
                    kus = stream.read(16384)
                    if not kus:
                        break
                    buffer.extend(kus)
                    konec = buffer.rfind(b'\xff\xd9')
                    if konec != -1:
                        start = buffer.rfind(b'\xff\xd8', 0, konec)
                        if start != -1:
                            self.posledni_jpeg = bytes(buffer[start:konec+2])
                            del buffer[:konec+2]
                    if len(buffer) > 200000:
                        buffer.clear()
            except:
                time.sleep(0.3)


    def aktualizuj_obrazovku(self, dt):
        if self.posledni_jpeg:
            data = io.BytesIO(self.posledni_jpeg)
            self.posledni_jpeg = None
            try:
                im = CoreImage(data, ext="jpg")
                self.video_obraz.texture = im.texture
            except:
                pass

    def stisk_klavesy(self, window, key, *args):
        if key == 27:  # Tlačítko Zpět / B
            return True
        return False

    def pohyb_osy(self, window, stickid, axisid, value):
        hodnota = round(value / 32768.0, 2)
        if abs(hodnota) < 0.14:
            hodnota = 0.0
            
        self.debug_label.text = f"Osa {axisid}: {hodnota}"
            
        if axisid == 1:        # Levá páčka dopředu/dozadu
            self.jizda = -hodnota
        elif axisid == 0:      # Levá páčka doleva/doprava
            self.zataceni = hodnota
        elif axisid == 3:      # Pravá páčka nahoru/dolů na Androidu
            self.vertikal = -hodnota
        elif axisid == 4:      # Levá spodní spoušť L2 na Androidu (ubírání LED)
            self.btn_minus = hodnota > 0.2

    def tlacitko_dolu(self, window, stickid, buttonid):
        self.debug_label.text = f"Tlačítko {buttonid}: DOLŮ"
        if buttonid == 0:      # A - Kamera dolů
            self.povel_kamera = -1
        elif buttonid == 3:    # Y - Kamera nahoru
            self.povel_kamera = 1
        elif buttonid == 1:    # B - Reset horizontu
            self.povel_reset = 1
        elif buttonid == 2:    # X - Režimy
            self.povel_prepnuti = 1
        elif buttonid in (4, 6, 9):  # Horní levé tlačítko L1 (Android podle typu)
            self.btn_plus = True
        elif buttonid in (7, 10):    # Spodní levé tlačítko L2 (pokud se hlásí jako tlačítko)
            self.btn_minus = True

    def tlacitko_nahoru(self, window, stickid, buttonid):
        if buttonid in (0, 3):
            self.povel_kamera = 0
        elif buttonid == 1:
            self.povel_reset = 0
        elif buttonid == 2:
            self.povel_prepnuti = 0
        elif buttonid in (4, 6, 9):
            self.btn_plus = False
        elif buttonid in (7, 10):
            self.btn_minus = False

    def odesli_povely_dronu(self, dt):
        povel_led = 1 if self.btn_plus else (-1 if self.btn_minus else 0)
        data_string = f"{self.jizda},{self.zataceni},{self.vertikal},{self.povel_kamera},{self.povel_reset},{self.povel_prepnuti},{povel_led}"
        try:
            self.sock.sendto(data_string.encode('utf-8'), (IP_DRONU, PORT_UDP))
            # Ihned po odeslání jednorázového impulzu ho vynulujeme, aby neproblikával!
            if self.povel_prepnuti == 1:
                self.povel_prepnuti = 0
        except:
            pass


class DronApp(App):
    def build(self):
        Window.clear_color = (0.05, 0.05, 0.05, 1)
        return DronKokpitLayout()
        
    def on_stop(self):
        self.root.bezi = False

if __name__ == '__main__':
    DronApp().run()
