import socket
import urllib.request
import io
import os
import json
import threading
import time
from kivy.app import App
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.core.image import Image as CoreImage
from kivy.clock import Clock
from kivy.core.window import Window

PORT_UDP = 5005

class DronKokpitLayout(FloatLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.config_soubor = os.path.join(App.get_running_app().user_data_dir, "ip_config.json")
        self.ip_dronu = self.nacti_ip()
        self.url_video = f"http://{self.ip_dronu}:8080/stream.mjpg"
        
        self.video_obraz = Image(allow_stretch=True, keep_ratio=True, size_hint=(1, 1))
        self.add_widget(self.video_obraz)
        
        # Kompaktní panel v pravém horním rohu pro změnu IP adresy bez překompilování APK
        panel_ip = BoxLayout(
            orientation='horizontal',
            size_hint=(None, None),
            size=(260, 38),
            pos_hint={'right': 0.99, 'top': 0.99},
            spacing=5
        )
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
        self.add_widget(panel_ip)
        
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.posledni_jpeg = None
        self.bezi = True
        self.restart_videa = False
        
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
            except:
                pass

    def vlakno_videa(self):
        while self.bezi:
            try:
                self.restart_videa = False
                stream = urllib.request.urlopen(self.url_video, timeout=4)
                bajt_data = b''
                while self.bezi and not self.restart_videa:
                    kus = stream.read(8192)
                    if not kus:
                        break
                    bajt_data += kus
                    konec = bajt_data.rfind(b'\xff\xd9')
                    if konec != -1:
                        start = bajt_data.rfind(b'\xff\xd8', 0, konec)
                        if start != -1:
                            self.posledni_jpeg = bajt_data[start:konec+2]
                            bajt_data = bajt_data[konec+2:]
                    if len(bajt_data) > 200000:
                        bajt_data = b''
            except:
                time.sleep(0.5)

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
        if key == 27 and not self.ip_input.focus:
            return True
        return False

    def pohyb_osy(self, window, stickid, axisid, value):
        hodnota = round(value / 32768.0, 2)
        if abs(hodnota) < 0.14:
            hodnota = 0.0
        if axisid == 1:
            self.jizda = -hodnota
        elif axisid == 0:
            self.zataceni = hodnota
        elif axisid == 3:
            self.vertikal = -hodnota
        elif axisid == 4:
            self.btn_minus = hodnota > 0.2

    def tlacitko_dolu(self, window, stickid, buttonid):
        if buttonid == 0:
            self.povel_kamera = -1
        elif buttonid == 3:
            self.povel_kamera = 1
        elif buttonid == 1:
            self.povel_reset = 1
        elif buttonid == 2:
            self.povel_prepnuti = 1
        elif buttonid in (4, 6, 9):
            self.btn_plus = True
        elif buttonid in (7, 10):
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
            self.sock.sendto(data_string.encode('utf-8'), (self.ip_dronu, PORT_UDP))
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
