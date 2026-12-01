import sys
import os
import logging
from datetime import datetime
import numpy as np
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pandas as pd
import openpyxl
import windnd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib import rcParams
import matplotlib.dates as mdates
from pathlib import Path
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

from calc import DataLoader
from core.calculator import Calculator
from core.deformation_analyzer import DeformationAnalyzer, SPEED_KMH_DEFAULT, THRESHOLD_SIGMA_DEFAULT

BG = "#f0f2f5"
FG = "#1a1a2e"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
PANEL_BG = "#ffffff"
HEADER_BG = "#e8eaf0"
GRID_COLOR = "#d1d5db"
CHART_BG = "#fafbfc"

CHANNEL_COLORS = ["#4CAF50", "#2196F3", "#FF9800", "#E91E63", "#9C27B0", "#00BCD4", "#FF5722"]


def _get_layer_color(layer_name, all_layer_names):
    """Получить цвет для слоя по его имени, сохраняя порядок."""
    try:
        # Извлекаем номер слоя из имени (например "Слой 1" -> 1, "Слой:1" -> 1)
        import re
        match = re.search(r'(\d+)', layer_name)
        if match:
            layer_num = int(match.group(1))
            # Индекс начинается с 0
            return CHANNEL_COLORS[(layer_num - 1) % len(CHANNEL_COLORS)]
    except:
        pass
    
    # Fallback: используем позицию в списке
    if layer_name in all_layer_names:
        idx = list(all_layer_names).index(layer_name)
        return CHANNEL_COLORS[idx % len(CHANNEL_COLORS)]
    
    return CHANNEL_COLORS[0]


def _sort_layer_names(layer_names):
    """Сортировать имена слоёв в естественном порядке (Слой 1, Слой 2, ...)."""
    import re
    def layer_key(name):
        match = re.search(r'(\d+)', name)
        return int(match.group(1)) if match else 0
    return sorted(layer_names, key=layer_key)



def _style_app():
    style = ttk.Style()
    style.theme_use("clam")

    style.configure(".", background=BG, foreground=FG, font=("Segoe UI", 10))
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 10))
    style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(12, 6))
    style.map("TButton",
              background=[("active", ACCENT_HOVER), ("!active", ACCENT)],
              foreground=[("active", "#ffffff"), ("!active", "#ffffff")])

    style.configure("Toolbar.TFrame", background="#1a1a2e")
    style.configure("Toolbar.TButton", background="#2563eb", foreground="#ffffff",
                     font=("Segoe UI", 10, "bold"), padding=(14, 7))
    style.map("Toolbar.TButton",
              background=[("active", "#3b82f6"), ("!active", "#2563eb")],
              foreground=[("active", "#ffffff"), ("!active", "#ffffff")])

    style.configure("ToolbarCsv.TButton", background="#16a34a", foreground="#ffffff",
                     font=("Segoe UI", 10, "bold"), padding=(14, 7))
    style.map("ToolbarCsv.TButton",
              background=[("active", "#22c55e"), ("!active", "#16a34a")],
              foreground=[("active", "#ffffff"), ("!active", "#ffffff")])

    style.configure("ToolbarClear.TButton", background="#64748b", foreground="#ffffff",
                     font=("Segoe UI", 10, "bold"), padding=(14, 7))
    style.map("ToolbarClear.TButton",
              background=[("active", "#475569"), ("!active", "#64748b")],
              foreground=[("active", "#ffffff"), ("!active", "#ffffff")])

    style.configure("Header.TLabel", background="#1a1a2e", foreground="#ffffff",
                     font=("Segoe UI", 11, "bold"))
    style.configure("Status.TLabel", background="#e2e8f0", foreground="#475569",
                     font=("Segoe UI", 9), padding=(10, 4))
    style.configure("Info.TLabel", background=BG, foreground="#64748b",
                     font=("Segoe UI", 9))

    style.configure("TLabelframe", background=PANEL_BG, foreground=FG,
                     font=("Segoe UI", 10, "bold"), relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", background=PANEL_BG, foreground=ACCENT,
                     font=("Segoe UI", 10, "bold"))

    style.configure("Treeview", background=PANEL_BG, foreground=FG,
                     fieldbackground=PANEL_BG, font=("Consolas", 10), rowheight=24)
    style.configure("Treeview.Heading", background=HEADER_BG, foreground=FG,
                     font=("Segoe UI", 10, "bold"), relief="flat")
    style.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", "#ffffff")])
    style.map("Treeview.Heading", background=[("active", "#d1d5db")])

    style.configure("TPanedwindow", background=BG)
    style.configure("Sash", sashthickness=6, background=GRID_COLOR)

    rcParams["font.family"] = "Segoe UI"
    rcParams["axes.facecolor"] = CHART_BG
    rcParams["figure.facecolor"] = CHART_BG
    rcParams["axes.edgecolor"] = GRID_COLOR
    rcParams["axes.labelcolor"] = FG
    rcParams["xtick.color"] = "#64748b"
    rcParams["ytick.color"] = "#64748b"


class DinamikaApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Обработка данных динамики")
        self.root.geometry("1500x850")
        self.root.minsize(1000, 600)
        self.root.state("zoomed")
        self.root.configure(bg=BG)

        self.loader = DataLoader()
        self.calculator = Calculator(self.loader)
        self.deformation_analyzer = None
        self._file_path = None
        self._channel_visibility = {}
        self._dynamics_file_path = None
        self._calibration_file_path = None
        self._selected_source_layer = None
        self._calib_sel_widgets = {}  # {layer: {sensor_var, left_var, right_var, ...}}
        self._calib_range_selection_active = False
        self._calib_range_selection_start = None
        self._calib_range_selection_rect = None
        self._calib_range_press_id = None
        self._calib_range_release_id = None
        self._calib_range_target = None
        self._calib_range_highlights = {}  # {layer: (left, right)}
        self._peak_range = None
        self._calculating = False
        self._deformation_zones = []
        self._current_deformation_zone = 0

        # Переменные для выбора диапазона тренда
        self._trend_selection_active = False
        self._trend_selection_zone_idx = None
        self._trend_selection_start = None
        self._trend_selection_rect = None
        self._trend_press_id = None
        self._trend_release_id = None

        # Переменные для привязок слоёв к тарировкам
        self.layer_calibration_mapping = {}  # {layer_name: calibration_file_path}
        self.mapping_widgets = {}  # {layer_name: (label, file_label, combo, button)}
        self.loaded_calibration_files = set()  # История всех загруженных файлов тарировки

        # Переменные для выбора участка вручную
        self._manual_zone_selection_active = False
        self._manual_zone_selection_start = None
        self._manual_zone_selection_rect = None
        self._manual_zone_press_id = None
        self._manual_zone_release_id = None
        self._manual_zone_motion_id = None
        
        # Timer для отложенного пересчёта после смены датчика
        self._calib_recalc_timer = None

        # Хранилище для toast-уведомлений
        self._toasts = []
        self._toast_counter = 0

        _style_app()
        self._build_ui()
    
    def _show_toast(self, title, message, progress=0, duration_ms=3000):
        """Показывает toast-уведомление в правом нижнем углу."""
        self._toast_counter += 1
        toast_id = self._toast_counter
        
        # Создаём окно toast
        toast = tk.Toplevel(self.root)
        toast.overrideredirect(True)
        toast.attributes('-topmost', True)
        
        # Стили toast - улучшенный дизайн
        toast_bg = "#1e293b"  # Более мягкий тёмный фон
        toast_fg = "#f8fafc"  # Светлый текст
        accent = "#3b82f6"    # Яркий акцент
        border_color = "#334155"  # Цвет границы
        
        # Размеры
        width = 350
        height = 90
        padding = 12
        
        # Позиция (правый нижний угол с отступом)
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        # Вычисляем позицию для нового toast (стек снизу вверх)
        base_y = screen_height - height - 20
        offset = len(self._toasts) * (height + 10)
        x = screen_width - width - 20
        y = base_y - offset
        
        toast.geometry(f"{width}x{height}+{x}+{y}")
        toast.configure(bg=toast_bg)
        
        # Добавляем цветную полосу слева
        accent_strip = tk.Frame(toast, bg=accent, width=4, height=height)
        accent_strip.place(x=0, y=0, relheight=1.0)
        
        # Контейнер
        container = ttk.Frame(toast, style="TFrame")
        container.pack(fill=tk.BOTH, expand=True, padx=padding+4, pady=padding)
        
        # Заголовок с иконкой
        title_frame = tk.Frame(container, bg=toast_bg)
        title_frame.pack(anchor=tk.W, fill=tk.X)
        
        # Иконка статуса
        icon_label = tk.Label(title_frame, text="●", font=("Segoe UI", 10), 
                              bg=toast_bg, fg=accent)
        icon_label.pack(side=tk.LEFT, padx=(0, 6))
        
        title_label = tk.Label(title_frame, text=title, font=("Segoe UI", 9, "bold"), 
                                background=toast_bg, foreground=accent)
        title_label.pack(side=tk.LEFT, anchor=tk.W)
        
        # Сообщение
        msg_label = tk.Label(container, text=message, font=("Segoe UI", 8),
                              background=toast_bg, foreground=toast_fg, wraplength=width - 60)
        msg_label.pack(anchor=tk.W, pady=(4, 6))
        
        # Progressbar с улучшенным стилем
        if progress >= 0:
            progress_var = tk.IntVar(value=int(progress))
            progress_bar = ttk.Progressbar(container, variable=progress_var, 
                                           maximum=100, mode='determinate', length=width - 60)
            progress_bar.pack(fill=tk.X)
            # Настраиваем стиль progressbar
            progress_bar.configure(style="Accent.Horizontal.TProgressbar")
        else:
            progress_var = None
            progress_bar = None
        
        # Сохраняем ссылку на toast
        toast_data = {
            'id': toast_id,
            'window': toast,
            'progress_var': progress_var,
            'progress_bar': progress_bar,
        }
        self._toasts.append(toast_data)
        
        # Автозакрытие через duration_ms
        if duration_ms > 0:
            self.root.after(duration_ms, lambda: self._close_toast(toast_id))
        
        return toast_id
    
    def _update_toast_progress(self, toast_id, progress):
        """Обновляет прогресс toast-уведомления."""
        for toast_data in self._toasts:
            if toast_data['id'] == toast_id and toast_data['progress_var'] is not None:
                toast_data['progress_var'].set(int(progress))
                break
    
    def _close_toast(self, toast_id):
        """Закрывает toast-уведомление."""
        for i, toast_data in enumerate(self._toasts):
            if toast_data['id'] == toast_id:
                try:
                    toast_data['window'].destroy()
                except:
                    pass
                self._toasts.pop(i)
                
                # Пересчитываем позиции оставшихся toast
                self._reposition_toasts()
                break
    
    def _reposition_toasts(self):
        """Пересчитывает позиции всех toast-уведомлений."""
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = 350
        height = 90
        base_y = screen_height - height - 20
        
        for i, toast_data in enumerate(self._toasts):
            offset = i * (height + 10)
            x = screen_width - width - 20
            y = base_y - offset
            toast_data['window'].geometry(f"{width}x{height}+{x}+{y}")

    def _build_ui(self):
        self._build_menu()

        outer = ttk.Frame(self.root)
        outer.pack(fill=tk.BOTH, expand=True)

        self._build_toolbar(outer)
        self._build_content(outer)
        self._build_statusbar()

        self.root.protocol("WM_DELETE_WINDOW", lambda: self.root.destroy())

    def _build_menu(self):
        menubar = tk.Menu(self.root, font=("Segoe UI", 10))
        file_menu = tk.Menu(menubar, tearoff=0, font=("Segoe UI", 10))
        file_menu.add_command(label="Открыть Excel...", command=self.load_file, accelerator="Ctrl+O")
        file_menu.add_separator()
        file_menu.add_command(label="Загрузить Динамика (CSV)...", command=self.load_dynamics_csv)
        file_menu.add_command(label="Загрузить Динамика (XLSX)...", command=self.load_dynamics_xlsx)
        file_menu.add_command(label="Загрузить Тарировка (CSV)...", command=self.load_calibration_csv)
        file_menu.add_command(label="Загрузить Тарировка (XLSX)...", command=self.load_calibration_xlsx)
        file_menu.add_command(label="Загрузить папку с тарировками...", command=self.load_calibration_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Загрузить Температуры (CSV)...", command=self.load_temperature)
        file_menu.add_separator()
        file_menu.add_command(label="Сохранить результат...", command=self.save_file, accelerator="Ctrl+S")
        file_menu.add_separator()
        file_menu.add_command(label="Выход", command=self.root.quit)
        menubar.add_cascade(label="Файл", menu=file_menu)
        self.root.config(menu=menubar)
        self.root.bind("<Control-o>", lambda e: self.load_file())
        self.root.bind("<Control-s>", lambda e: self.save_file())

    def _build_toolbar(self, parent):
        tb = ttk.Frame(parent, style="Toolbar.TFrame")
        tb.pack(fill=tk.X, padx=0, pady=0)

        ttk.Label(tb, text="  Динамика", style="Header.TLabel").pack(side=tk.LEFT, padx=(12, 20))

        ttk.Button(tb, text="Открыть Excel", style="Toolbar.TButton",
                   command=self.load_file).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(tb, text="Динамика (CSV/XLSX)", style="ToolbarCsv.TButton",
                   command=self.load_dynamics_csv).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(tb, text="Тарировка (CSV/XLSX)", style="ToolbarCsv.TButton",
                   command=self.load_calibration_csv).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(tb, text="📁 Папка тарировок", style="ToolbarCsv.TButton",
                   command=self.load_calibration_folder).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(tb, text="Сохранить", style="Toolbar.TButton",
                   command=self.save_file).pack(side=tk.LEFT, padx=3, pady=6)

        ttk.Separator(tb, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=6)

        ttk.Button(tb, text="Температуры (CSV/XLSX)", style="ToolbarCsv.TButton",
                   command=self.load_temperature).pack(side=tk.LEFT, padx=3, pady=6)

        ttk.Separator(tb, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=6)

        self.analyze_deform_btn = ttk.Button(tb, text="🔍 Анализ деформаций", style="Toolbar.TButton",
                                              command=self._analyze_deformations)
        self.analyze_deform_btn.pack(side=tk.LEFT, padx=3, pady=6)

        # Кнопка очистки всех данных
        ttk.Button(tb, text="🗑 Очистить все", style="ToolbarClear.TButton",
                   command=self._clear_all_data).pack(side=tk.LEFT, padx=3, pady=6)

        self.file_label = ttk.Label(tb, text="Файл не загружен", style="Header.TLabel")
        self.file_label.pack(side=tk.RIGHT, padx=15)

    def _build_content(self, parent):
        self.global_notebook = ttk.Notebook(parent)
        self.global_notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 0))

        self.tab_deform = ttk.Frame(self.global_notebook)
        self.global_notebook.add(self.tab_deform, text="  Деформации  ")

        self.tab_temp = ttk.Frame(self.global_notebook)
        self.global_notebook.add(self.tab_temp, text="  Температуры  ")

        # Новая вкладка для анализа деформаций
        self.tab_analysis = ttk.Frame(self.global_notebook)
        self.global_notebook.add(self.tab_analysis, text="  Анализ деформаций  ")

        self._build_deform_tab(self.tab_deform)
        self._build_temp_tab(self.tab_temp)
        
        # Добавляем панель анализа деформаций в отдельную вкладку
        self._build_deformation_panel(self.tab_analysis)

    def _build_deform_tab(self, parent):
        main_paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
        main_paned.pack(fill=tk.BOTH, expand=True)

        top_paned = ttk.PanedWindow(main_paned, orient=tk.HORIZONTAL)
        main_paned.add(top_paned, weight=1)

        left_frame = ttk.LabelFrame(top_paned, text=" Динамика — Исходные данные (Drop CSV/XLSX)")
        top_paned.add(left_frame, weight=3)
        src_btn_frame = ttk.Frame(left_frame)
        src_btn_frame.pack(fill=tk.X, padx=4, pady=(4, 0))
        ttk.Button(src_btn_frame, text="Сброс", style="ToolbarCsv.TButton",
                   command=self._reset_dynamics).pack(side=tk.RIGHT, padx=2)
        self.source_notebook = ttk.Notebook(left_frame)
        self.source_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self._source_tabs = {}
        self.source_notebook.bind("<<NotebookTabChanged>>", self._on_source_tab_changed)

        # Панель управления привязками слоёв к тарировкам
        mapping_frame = ttk.LabelFrame(top_paned, text=" Привязка слоёв к тарировкам ")
        top_paned.add(mapping_frame, weight=1)
        
        # Скроллируемый фрейм для списка привязок
        mapping_canvas = tk.Canvas(mapping_frame, height=200)
        mapping_scrollbar = ttk.Scrollbar(mapping_frame, orient="vertical", command=mapping_canvas.yview)
        self.mapping_content = ttk.Frame(mapping_canvas)
        
        self.mapping_content.bind(
            "<Configure>",
            lambda e: mapping_canvas.configure(scrollregion=mapping_canvas.bbox("all"))
        )
        
        mapping_canvas.create_window((0, 0), window=self.mapping_content, anchor="nw")
        mapping_canvas.configure(yscrollcommand=mapping_scrollbar.set)
        
        mapping_canvas.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        mapping_scrollbar.pack(side="right", fill="y")
        
        # Словарь для хранения привязок слой -> файл тарировки
        self.layer_calibration_mapping = {}
        self.mapping_widgets = {}

        right_frame = ttk.LabelFrame(top_paned, text=" Тарировка — Калибровочная кривая (Drop CSV/XLSX)")
        top_paned.add(right_frame, weight=2)
        cal_btn_frame = ttk.Frame(right_frame)
        cal_btn_frame.pack(fill=tk.X, padx=4, pady=(4, 0))
        ttk.Button(cal_btn_frame, text="Сброс", style="ToolbarCsv.TButton",
                   command=self._reset_calibration).pack(side=tk.RIGHT, padx=2)
        self.calib_notebook = ttk.Notebook(right_frame)
        self.calib_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self._calib_tabs = {}

        # Drag-and-drop — hook root window, determine zone by mouse position
        windnd.hook_dropfiles(self.root, func=self._on_drop_root)

        raw_chart_frame = ttk.LabelFrame(top_paned, text=" Данные динамики ")
        top_paned.add(raw_chart_frame, weight=3)

        # Pack toolbar and toggle frames first (at bottom)
        self.channel_toggle_frame = ttk.Frame(raw_chart_frame)
        self.channel_toggle_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 2))

        raw_tb = ttk.Frame(raw_chart_frame)
        raw_tb.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))
        self.raw_toolbar_frame = raw_tb

        # Create notebook and tabs
        self.raw_notebook = ttk.Notebook(raw_chart_frame)

        self.tab_time = ttk.Frame(self.raw_notebook)
        self.raw_notebook.add(self.tab_time, text="  Динамика  ")

        self.tab_disp = ttk.Frame(self.raw_notebook)
        self.raw_notebook.add(self.tab_disp, text="  Тарировка  ")

        self.tab_magnet = ttk.Frame(self.raw_notebook)
        self.raw_notebook.add(self.tab_magnet, text="  Положение магнита  ")

        self.raw_fig = Figure(figsize=(5, 3), dpi=100)
        self.raw_ax = self.raw_fig.add_subplot(111)
        self.raw_canvas = FigureCanvasTkAgg(self.raw_fig, master=self.tab_time)
        self.raw_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.disp_fig = Figure(figsize=(5, 3), dpi=100)
        self.disp_ax = self.disp_fig.add_subplot(111)
        self.disp_canvas = FigureCanvasTkAgg(self.disp_fig, master=self.tab_disp)
        self.disp_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.magnet_fig = Figure(figsize=(5, 3), dpi=100)
        self.magnet_ax = self.magnet_fig.add_subplot(111)
        self.magnet_canvas = FigureCanvasTkAgg(self.magnet_fig, master=self.tab_magnet)
        self.magnet_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Pack notebook last (fills remaining space above toolbar/toggles)
        self.raw_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self.raw_toolbar = NavigationToolbar2Tk(self.raw_canvas, raw_tb)
        self.raw_toolbar.update()
        self.disp_toolbar = NavigationToolbar2Tk(self.disp_canvas, raw_tb)
        self.disp_toolbar.pack_forget()
        self.magnet_toolbar = NavigationToolbar2Tk(self.magnet_canvas, raw_tb)
        self.magnet_toolbar.pack_forget()

        self.raw_notebook.bind("<<NotebookTabChanged>>", self._on_raw_tab_changed)

        calib_sel_frame = ttk.LabelFrame(top_paned, text=" Выбор тарировки ")
        top_paned.add(calib_sel_frame, weight=2)

        calib_sel_btn_frame = ttk.Frame(calib_sel_frame)
        calib_sel_btn_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))
        ttk.Button(calib_sel_btn_frame, text="Применить", style="ToolbarCsv.TButton",
                   command=self._apply_calib_selection).pack(side=tk.LEFT, padx=2)
        ttk.Button(calib_sel_btn_frame, text="Сбросить вручную", style="ToolbarCsv.TButton",
                   command=self._reset_calib_manual).pack(side=tk.LEFT, padx=2)
        self.calib_sel_info_label = ttk.Label(calib_sel_btn_frame, text="", style="Info.TLabel")
        self.calib_sel_info_label.pack(side=tk.LEFT, padx=8)

        calib_sel_container = ttk.Frame(calib_sel_frame)
        calib_sel_container.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.calib_sel_canvas = tk.Canvas(calib_sel_container, bg=PANEL_BG, highlightthickness=0)
        calib_sel_vsb = ttk.Scrollbar(calib_sel_container, orient=tk.VERTICAL,
                                       command=self.calib_sel_canvas.yview)
        self.calib_sel_inner = ttk.Frame(self.calib_sel_canvas)
        self.calib_sel_inner.bind(
            "<Configure>",
            lambda e: self.calib_sel_canvas.configure(scrollregion=self.calib_sel_canvas.bbox("all"))
        )
        self.calib_sel_canvas.create_window((0, 0), window=self.calib_sel_inner, anchor="nw")
        self.calib_sel_canvas.configure(yscrollcommand=calib_sel_vsb.set)
        self.calib_sel_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        calib_sel_vsb.pack(side=tk.RIGHT, fill=tk.Y)

        bot_paned = ttk.PanedWindow(main_paned, orient=tk.HORIZONTAL)
        main_paned.add(bot_paned, weight=3)

        res = ttk.LabelFrame(bot_paned, text=" Результат расчёта ")
        bot_paned.add(res, weight=2)
        self.tree_result = self._make_tree(res)

        chart = ttk.LabelFrame(bot_paned, text=" График: Перемещение от времени ")
        bot_paned.add(chart, weight=3)

        self.result_fig = Figure(figsize=(7, 4), dpi=100)
        self.result_ax = self.result_fig.add_subplot(111)

        # Pack toggle frame and toolbar first (at bottom)
        self.result_toggle_frame = ttk.Frame(chart)
        self.result_toggle_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 2))

        tb_frame = ttk.Frame(chart)
        tb_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))

        # Create and pack canvas last (fills remaining space)
        self.result_canvas = FigureCanvasTkAgg(self.result_fig, master=chart)
        self.result_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self.result_canvas.mpl_connect('motion_notify_event', self._on_result_motion)
        self.result_canvas.mpl_connect('axes_leave_event', self._on_result_leave)

        self.result_toolbar = NavigationToolbar2Tk(self.result_canvas, tb_frame)
        self.result_toolbar.update()

    def _build_deformation_panel(self, parent):
        """Создание панели анализа деформаций в отдельном окне."""
        # Основной фрейм с прокруткой
        self.deform_main_frame = ttk.LabelFrame(parent, text=" Анализ деформаций ")
        self.deform_main_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 0))
        
        # Контейнер для скролла
        deform_container = ttk.Frame(self.deform_main_frame)
        deform_container.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        
        self.deform_canvas = tk.Canvas(deform_container, bg=PANEL_BG, highlightthickness=0)
        deform_vsb = ttk.Scrollbar(deform_container, orient=tk.VERTICAL, command=self.deform_canvas.yview)
        self.deform_inner = ttk.Frame(self.deform_canvas)
        
        self.deform_inner.bind(
            "<Configure>",
            lambda e: self.deform_canvas.configure(scrollregion=self.deform_canvas.bbox("all"))
        )
        
        self.deform_canvas.create_window((0, 0), window=self.deform_inner, anchor="nw")
        self.deform_canvas.configure(yscrollcommand=deform_vsb.set)
        
        self.deform_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        deform_vsb.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Панель управления анализом деформаций (скрыта, кнопка вынесена в toolbar)
        deform_ctrl_frame = ttk.Frame(self.deform_inner)
        deform_ctrl_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(4, 0))
        
        ttk.Label(deform_ctrl_frame, text="Скорость, км/ч:").pack(side=tk.LEFT, padx=(15, 5))
        self.deform_speed_var = tk.StringVar(value=str(SPEED_KMH_DEFAULT))
        self.deform_speed_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_speed_var, width=8)
        self.deform_speed_entry.pack(side=tk.LEFT)
        
        # ttk.Label(deform_ctrl_frame, text="Порог, σ:").pack(side=tk.LEFT, padx=(15, 5))
        self.deform_threshold_var = tk.StringVar(value=str(THRESHOLD_SIGMA_DEFAULT))
        self.deform_threshold_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_threshold_var, width=8)
        # self.deform_threshold_entry.pack(side=tk.LEFT)
        
        ttk.Label(deform_ctrl_frame, text="Расстояние между осями, м:").pack(side=tk.LEFT, padx=(15, 5))
        self.deform_axis_distance_var = tk.StringVar(value="2.5")
        self.deform_axis_distance_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_axis_distance_var, width=8)
        self.deform_axis_distance_entry.pack(side=tk.LEFT)
        # Привязываем обработчик изменения расстояния для обновления скорости
        self.deform_axis_distance_var.trace_add("write", self._on_axis_distance_changed)
        
        self.deform_status_label = ttk.Label(deform_ctrl_frame, text="", style="Info.TLabel")
        self.deform_status_label.pack(side=tk.LEFT, padx=15)
        
        # Notebook для вкладок участков деформаций
        self.deformation_notebook = ttk.Notebook(self.deform_inner)
        self.deformation_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self._deformation_tabs = {}
        self.deformation_notebook.bind("<<NotebookTabChanged>>", self._on_deformation_tab_changed)
        
        # Инициализация пустой вкладки
        default_frame = ttk.Frame(self.deformation_notebook)
        self.deformation_notebook.add(default_frame, text="  Нет данных  ")
        lbl = ttk.Label(default_frame, text="Нажмите кнопку 'Анализировать деформации' для начала анализа",
                       background=PANEL_BG, foreground="#94a3b8",
                       font=("Segoe UI", 10, "italic"))
        lbl.pack(expand=True, pady=20)
        self._deformation_tabs["Нет данных"] = default_frame

    def _build_temp_tab(self, parent):
        self._temp_file_path = None
        self._temp_channel_vars = {}

        main_paned = ttk.PanedWindow(parent, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True)

        left_frame = ttk.LabelFrame(main_paned, text=" Температуры — Исходные данные ")
        main_paned.add(left_frame, weight=2)
        self.temp_tree_frame = ttk.Frame(left_frame)
        self.temp_tree_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.temp_tree = self._make_tree(self.temp_tree_frame)

        right_paned = ttk.PanedWindow(main_paned, orient=tk.VERTICAL)
        main_paned.add(right_paned, weight=3)

        chart_frame = ttk.LabelFrame(right_paned, text=" Температура ")
        right_paned.add(chart_frame, weight=3)

        # Pack toggle frame and toolbar first (at bottom)
        self.temp_toggle_frame = ttk.Frame(chart_frame)
        self.temp_toggle_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 2))

        temp_tb = ttk.Frame(chart_frame)
        temp_tb.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))

        # Create and pack canvas last (fills remaining space)
        self.temp_fig = Figure(figsize=(7, 4), dpi=100)
        self.temp_ax = self.temp_fig.add_subplot(111)
        self.temp_canvas = FigureCanvasTkAgg(self.temp_fig, master=chart_frame)
        self.temp_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self.temp_canvas.mpl_connect('motion_notify_event', self._on_temp_motion)
        self.temp_canvas.mpl_connect('axes_leave_event', self._on_temp_leave)

        self.temp_toolbar = NavigationToolbar2Tk(self.temp_canvas, temp_tb)
        self.temp_toolbar.update()

        stats_frame = ttk.LabelFrame(right_paned, text=" Статистика ")
        right_paned.add(stats_frame, weight=1)

        self.temp_stats_text = tk.Text(stats_frame, wrap=tk.WORD, font=("Consolas", 10),
                                        bg=PANEL_BG, fg=FG, borderwidth=0, highlightthickness=0)
        self.temp_stats_text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

    def _on_temp_motion(self, event):
        tk_canvas = self.temp_canvas.get_tk_widget()
        tk_canvas.delete("crosshair")
        if event.inaxes != self.temp_ax or event.xdata is None:
            return
        x, y = event.xdata, event.ydata
        px = event.x
        py = self.temp_fig.bbox.height - event.y
        w = tk_canvas.winfo_width()
        h = tk_canvas.winfo_height()

        # Vertical line
        tk_canvas.create_line(px, 0, px, h, fill='#aaaaaa', dash=(4, 4), tags="crosshair")

        # X value label at top
        dt = mdates.num2date(x)
        text = dt.strftime("%d.%m.%Y %H:%M")
        text_w = len(text) * 5 + 10
        tk_canvas.create_rectangle(px - text_w // 2, 1, px + text_w // 2, 17,
                                    fill='#ffffcc', outline='#aaaaaa', tags="crosshair")
        tk_canvas.create_text(px, 9, text=text, fill='#333333',
                               font=("Segoe UI", 8), tags="crosshair")

        # Find and show values at intersections with each visible channel
        if self.loader.temp_channels and self.loader.temp_time is not None:
            time_vals = self.loader.temp_time
            x_num = mdates.date2num(x) if isinstance(x, (datetime, pd.Timestamp)) else x
            time_num = mdates.date2num(time_vals) if hasattr(time_vals, 'dtype') else np.array(time_vals, dtype=float)
            idx = np.argmin(np.abs(time_num - x_num))

            for i, (ch_name, ch_data) in enumerate(self.loader.temp_channels.items()):
                visible = True
                if hasattr(self, '_temp_channel_vars') and ch_name in self._temp_channel_vars:
                    visible = self._temp_channel_vars[ch_name].get()
                if not visible:
                    continue

                val = ch_data[idx] if idx < len(ch_data) else None
                if val is None:
                    continue

                color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]

                # Convert data coords to figure-pixel coords (origin bottom-left),
                # then flip Y for canvas (origin top-left)
                disp_x, disp_y = self.temp_ax.transData.transform((x_num, val))
                canvas_y = self.temp_fig.bbox.height - disp_y

                # Draw dot at intersection
                r = 4
                tk_canvas.create_oval(disp_x - r, canvas_y - r, disp_x + r, canvas_y + r,
                                       fill=color, outline='white', width=1, tags="crosshair")

                # Draw value label
                label = f"{ch_name}: {val:.1f}"
                text_w = len(label) * 6 + 8
                lx = disp_x + 12
                ly = canvas_y
                if lx + text_w > w - 5:
                    lx = disp_x - text_w - 12
                if ly < 10:
                    ly = 10
                if ly > h - 10:
                    ly = h - 10
                tk_canvas.create_rectangle(lx - 2, ly - 10, lx + text_w, ly + 10,
                                            fill='#ffffcc', outline=color, tags="crosshair")
                tk_canvas.create_text(lx, ly, text=label, fill=color,
                                       font=("Segoe UI", 8, "bold"), anchor='w', tags="crosshair")

    def _on_temp_leave(self, event):
        self.temp_canvas.get_tk_widget().delete("crosshair")

    def _build_statusbar(self):
        sb = ttk.Frame(self.root, style="Status.TFrame")
        sb.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(sb, textvariable=self.status_var, style="Status.TLabel").pack(side=tk.LEFT)

        self.stats_var = tk.StringVar(value="")
        ttk.Label(sb, textvariable=self.stats_var, style="Status.TLabel").pack(side=tk.RIGHT)
        
        # Progressbar для отображения прогресса расчёта по слоям
        self.calc_progress_var = tk.IntVar(value=0)
        self.calc_progress_bar = ttk.Progressbar(sb, variable=self.calc_progress_var, 
                                                  maximum=100, mode='determinate', length=200)
        self.calc_progress_bar.pack(side=tk.RIGHT, padx=10)
        self.calc_progress_label = ttk.Label(sb, text="", style="Info.TLabel", width=25)
        self.calc_progress_label.pack(side=tk.RIGHT, padx=5)

    def _make_tree(self, parent):
        container = ttk.Frame(parent)
        container.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        tree = ttk.Treeview(container, show="headings", selectmode="browse")
        vsb = ttk.Scrollbar(container, orient=tk.VERTICAL, command=tree.yview)
        hsb = ttk.Scrollbar(container, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)
        return tree

    def _populate_tree(self, tree, df):
        tree.delete(*tree.get_children())
        if df is None or df.empty:
            return
        cols = list(df.columns)
        tree["columns"] = cols
        for c in cols:
            tree.heading(c, text=c)
            tree.column(c, width=130, minwidth=80, anchor=tk.CENTER)
        for i, (_, row) in enumerate(df.iterrows()):
            vals = [str(v) if pd.notna(v) else "" for v in row]
            tag = "even" if i % 2 == 0 else "odd"
            tree.insert("", tk.END, values=vals, tags=(tag,))
        tree.tag_configure("even", background="#f8fafc")
        tree.tag_configure("odd", background="#ffffff")

    def _populate_notebook_tabs(self, notebook, tabs_dict, channels, time_col):
        for t in tabs_dict.values():
            notebook.forget(t)
        tabs_dict.clear()

        if not channels:
            return

        for ch_name, ch_data in channels.items():
            frame = ttk.Frame(notebook)
            tabs_dict[ch_name] = frame
            notebook.add(frame, text=f"  {ch_name}  ")
            tree = self._make_tree(frame)
            df = pd.DataFrame({"Время, мсек": time_col, "Датчик Холла": ch_data})
            self._populate_tree(tree, df)

    def _show_single_tab(self, notebook, tabs_dict, label, df):
        for t in tabs_dict.values():
            notebook.forget(t)
        tabs_dict.clear()
        if df is None or df.empty:
            return
        frame = ttk.Frame(notebook)
        tabs_dict[label] = frame
        notebook.add(frame, text=f"  {label}  ")
        tree = self._make_tree(frame)
        self._populate_tree(tree, df)

    def _update_channel_toggles(self):
        for w in self.channel_toggle_frame.winfo_children():
            w.destroy()
        for w in self.result_toggle_frame.winfo_children():
            w.destroy()

        if not self.loader.dynamics_channels:
            return

        ttk.Label(self.channel_toggle_frame, text="Слои:", background=BG,
                  font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(4, 4))

        self._channel_vars = {}
        # Сортируем слои по порядку
        sorted_layers = _sort_layer_names(list(self.loader.dynamics_channels.keys()))
        for ch_name in sorted_layers:
            is_zero = np.all(self.loader.dynamics_channels[ch_name] == 0)
            var = tk.BooleanVar(value=not is_zero)
            self._channel_vars[ch_name] = var
            color = _get_layer_color(ch_name, sorted_layers)
            cb = tk.Checkbutton(self.channel_toggle_frame, text=ch_name, variable=var,
                                bg=BG, fg=color, selectcolor=BG,
                                activebackground=BG, activeforeground=color,
                                font=("Segoe UI", 9, "bold"),
                                command=self._draw_raw_chart)
            cb.pack(side=tk.LEFT, padx=2)

        if self.loader.calib_channels:
            names = list(self.loader.calib_channels.keys())
            self._selected_calib = None

        if self.loader.result_channels:
            ttk.Label(self.result_toggle_frame, text="Результат:", background=BG,
                      font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(4, 4))

            self._result_vars = {}
            # Сортируем слои по порядку
            sorted_result_layers = _sort_layer_names(list(self.loader.result_channels.keys()))
            for ch_name in sorted_result_layers:
                var = tk.BooleanVar(value=True)
                self._result_vars[ch_name] = var
                color = _get_layer_color(ch_name, sorted_result_layers)
                cb = tk.Checkbutton(self.result_toggle_frame, text=ch_name, variable=var,
                                    bg=BG, fg=color, selectcolor=BG,
                                    activebackground=BG, activeforeground=color,
                                    font=("Segoe UI", 9, "bold"),
                                    command=self._draw_result_chart)
                cb.pack(side=tk.LEFT, padx=2)

    def load_file(self):
        path = filedialog.askopenfilename(
            title="Выберите Excel-файл",
            filetypes=[("Excel файлы", "*.xlsx"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка файла...")
            self.file_label.configure(text="Загрузка...")
            
            # Мгновенная загрузка без блокировки UI
            self.loader.load_excel(path)
            self._file_path = Path(path)

            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, self._finalize_load_file)
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
            self.file_label.configure(text="Ошибка")
    
    def _finalize_load_file(self):
        """Финализация загрузки файла в главном потоке."""
        try:
            # Show tabs per layer if channels were loaded
            if self.loader.dynamics_channels:
                self._populate_notebook_tabs(self.source_notebook, self._source_tabs,
                                             self.loader.dynamics_channels, self.loader.dynamics_time)
            else:
                self._show_single_tab(self.source_notebook, self._source_tabs,
                                       "Данные", self.loader.source_data)

            if self.loader.calib_channels:
                self._populate_notebook_tabs(self.calib_notebook, self._calib_tabs,
                                             self.loader.calib_channels, self.loader.calib_disp)
            else:
                self._show_single_tab(self.calib_notebook, self._calib_tabs,
                                       "Тарировка", self.loader.calib_data)
            self.tree_result.delete(*self.tree_result.get_children())

            self.result_ax.clear()
            self.result_ax.text(0.5, 0.5, "Выполняется расчёт...",
                                ha="center", va="center", transform=self.result_ax.transAxes,
                                fontsize=13, color="#94a3b8", style="italic")
            self.result_ax.set_axis_off()
            self.result_fig.tight_layout()
            self.result_canvas.draw()

            self._update_channel_toggles()
            self._draw_raw_chart()

            src_n = len(self.loader.source_data) if self.loader.source_data is not None else 0
            cal_n = len(self.loader.calib_data) if self.loader.calib_data is not None else 0
            self.file_label.configure(text=self._file_path.name)
            self.status_var.set(f"Загружено: {self._file_path.name}")
            self.stats_var.set(f"Исходных: {src_n}  |  Калибровка: {cal_n} точек")

            self.calculate()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
            self.file_label.configure(text="Ошибка")

    def _on_drop_root(self, files):
        """Determine drop zone by mouse position and load the file."""
        if not files:
            return
        path = files[0].decode('mbcs') if isinstance(files[0], bytes) else str(files[0])
        if not path:
            return

        # Get mouse position and find which widget is under cursor
        mx = self.root.winfo_pointerx()
        my = self.root.winfo_pointery()
        widget = self.root.winfo_containing(mx, my)

        # Walk up the widget tree to find if we're in source or calibration area
        in_source = False
        in_calib = False
        w = widget
        while w is not None:
            if w == self.source_notebook:
                in_source = True
                break
            if w == self.calib_notebook:
                in_calib = True
                break
            try:
                w = w.master
            except:
                break

        if in_source:
            self._on_drop_dynamics(files)
        elif in_calib:
            self._on_drop_calibration(files)
        else:
            # Default: try to determine by horizontal position
            src_x = self.source_notebook.winfo_rootx()
            src_w = self.source_notebook.winfo_width()
            if mx >= src_x and mx <= src_x + src_w:
                self._on_drop_dynamics(files)
            else:
                self._on_drop_calibration(files)

    def _on_drop_dynamics(self, files):
        if not files:
            return
        path = files[0].decode('mbcs') if isinstance(files[0], bytes) else str(files[0])
        if not path:
            return
        try:
            self.status_var.set("Загрузка динамики...")
            
            # Мгновенная загрузка без блокировки UI
            if path.lower().endswith('.xlsx'):
                self.loader.load_dynamics_xlsx(path)
            else:
                self.loader.load_dynamics_csv(path)
            self._dynamics_file_path = Path(path)
            self.loader.per_layer_calib = {}

            if self._file_path is None:
                self._file_path = self._dynamics_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_dynamics_load())
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_dynamics_load(self):
        """Финализация загрузки динамики в главном потоке."""
        try:
            self._populate_notebook_tabs(self.source_notebook, self._source_tabs,
                                         self.loader.dynamics_channels, self.loader.dynamics_time)
            self._update_channel_toggles()
            self._draw_raw_chart()

            n_ch = len(self.loader.dynamics_channels)
            self.file_label.configure(text=f"Динамика: {self._dynamics_file_path.name}")
            self.status_var.set(f"Загружена динамика: {self._dynamics_file_path.name} ({n_ch} каналов)")

            if self.loader.calib_data is not None:
                self.calculate()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def _on_drop_calibration(self, files):
        if not files:
            return
        if not self.loader.dynamics_channels:
            messagebox.showwarning("Внимание", "Сначала загрузите файл Динамики.")
            return
        path = files[0].decode('mbcs') if isinstance(files[0], bytes) else str(files[0])
        if not path:
            return
        try:
            self.status_var.set("Загрузка тарировки...")
            
            # Мгновенная загрузка без блокировки UI
            layer_name = self._selected_source_layer
            if not layer_name:
                layer_name = list(self.loader.dynamics_channels.keys())[0]

            self.loader.load_calibration_for_layer(path, layer_name)
            self._calibration_file_path = Path(path)

            if self._file_path is None:
                self._file_path = self._calibration_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_calibration_load(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_calibration_load(self, layer_name):
        """Финализация загрузки тарировки в главном потоке."""
        try:
            self._update_calib_notebook_for_layer()

            n_loaded = len(self.loader.per_layer_calib)
            n_total = len(self.loader.dynamics_channels)
            self.status_var.set(f"Тарировка загружена для {layer_name} ({n_loaded}/{n_total} слоёв)")

            # Расчёт только для конкретного слоя вместо пересчета всех
            if self.loader.dynamics_channels and layer_name in self.loader.dynamics_channels:
                self.loader.calculate_single_layer(layer_name)
            else:
                self.calculate()
            
            # Обновляем интерфейс после расчёта слоя
            self.root.after(0, lambda: self._update_ui_after_layer_calc(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _update_ui_after_layer_calc(self, layer_name):
        """Обновление UI после расчёта отдельного слоя."""
        try:
            # Обновляем таблицу результатов
            if self.loader.result_df is not None:
                self._populate_tree(self.tree_result, self.loader.result_df)
            
            # Обновляем графики
            self._draw_result_chart()
            self._draw_disp_chart(draw_magnet=False)
            self._draw_magnet_chart()
            
            # Обновляем панель выбора калибровки
            self._update_calib_selection_panel()
            
            # Обновляем информацию о каналах
            self._update_channel_toggles()
            
            # Обновляем статус
            mn = self.loader.result_df.iloc[:, 1].min() if self.loader.result_df is not None else 0
            mx = self.loader.result_df.iloc[:, 1].max() if self.loader.result_df is not None else 0
            mag = self.loader.magnet_info
            n_ch = len(self.loader.result_channels) if self.loader.result_channels else 1
            self.stats_var.set(f"Каналов: {n_ch}  |  Результат: {len(self.loader.result_df)} точек  |  {mn} — {mx} мм  |  {mag}")
        except Exception as e:
            logger.error(f"Ошибка обновления UI после расчёта слоя: {e}")

    def load_dynamics_csv(self):
        path = filedialog.askopenfilename(
            title="Выберите файл Динамика (CSV/XLSX)",
            filetypes=[("Все файлы", "*.csv *.xlsx"), ("CSV файлы", "*.csv"), ("Excel файлы", "*.xlsx")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка динамики...")
            
            # Мгновенная загрузка без блокировки UI
            if path.lower().endswith('.xlsx'):
                self.loader.load_dynamics_xlsx(path)
            else:
                self.loader.load_dynamics_csv(path)
            self._dynamics_file_path = Path(path)
            self.loader.per_layer_calib = {}

            if self._file_path is None:
                self._file_path = self._dynamics_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_dynamics_csv_load())
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_dynamics_csv_load(self):
        """Финализация загрузки CSV динамики в главном потоке."""
        try:
            self._populate_notebook_tabs(self.source_notebook, self._source_tabs,
                                         self.loader.dynamics_channels, self.loader.dynamics_time)
            self._update_channel_toggles()
            self._draw_raw_chart()

            n_ch = len(self.loader.dynamics_channels)
            src_n = len(self.loader.source_data) if self.loader.source_data is not None else 0
            self.file_label.configure(text=f"Динамика: {self._dynamics_file_path.name}")
            self.status_var.set(f"Загружена динамика: {self._dynamics_file_path.name} ({n_ch} каналов)")

            # Обновляем автоматические диапазоны для пиков после загрузки динамики
            self._update_auto_peak_ranges()

            if self.loader.calib_data is not None:
                self.calculate()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def load_calibration_csv(self):
        if not self.loader.dynamics_channels:
            messagebox.showwarning("Внимание", "Сначала загрузите файл Динамики.")
            return
        path = filedialog.askopenfilename(
            title="Выберите файл Тарировка (CSV/XLSX)",
            filetypes=[("Все файлы", "*.csv *.xlsx"), ("CSV файлы", "*.csv"), ("Excel файлы", "*.xlsx")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка тарировки...")
            
            # Мгновенная загрузка без блокировки UI
            layer_name = self._selected_source_layer
            if not layer_name:
                layer_name = list(self.loader.dynamics_channels.keys())[0]

            self.loader.load_calibration_for_layer(path, layer_name)
            self._calibration_file_path = Path(path)

            if self._file_path is None:
                self._file_path = self._calibration_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_calibration_csv_load(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_calibration_csv_load(self, layer_name):
        """Финализация загрузки CSV тарировки в главном потоке."""
        try:
            self._update_calib_notebook_for_layer()

            n_loaded = len(self.loader.per_layer_calib)
            n_total = len(self.loader.dynamics_channels)
            self.status_var.set(f"Тарировка загружена для {layer_name} ({n_loaded}/{n_total} слоёв)")

            if self._dynamics_file_path:
                self.file_label.configure(
                    text=f"Динамика: {self._dynamics_file_path.name}  |  Тарировка: {self._calibration_file_path.name}")
            else:
                self.file_label.configure(text=f"Тарировка: {self._calibration_file_path.name}")

            # Расчёт только для конкретного слоя вместо пересчета всех
            if self.loader.dynamics_channels and layer_name in self.loader.dynamics_channels:
                self.loader.calculate_single_layer(layer_name)
            else:
                self.calculate()
            
            # Обновляем интерфейс после расчёта слоя
            self.root.after(0, lambda: self._update_ui_after_layer_calc(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def load_calibration_folder(self):
        """Загрузка папки с файлами тарировок."""
        if not self.loader.dynamics_channels:
            messagebox.showwarning("Внимание", "Сначала загрузите файл Динамики.")
            return
        
        folder_path = filedialog.askdirectory(title="Выберите папку с файлами тарировок")
        if not folder_path:
            return
        
        try:
            self.status_var.set("Загрузка тарировок из папки...")
            
            # Получаем все CSV и XLSX файлы из папки
            folder = Path(folder_path)
            calib_files = sorted(list(folder.glob("*.csv")) + list(folder.glob("*.xlsx")))
            
            if not calib_files:
                messagebox.showwarning("Внимание", "В выбранной папке нет CSV или XLSX файлов.")
                return
            
            # Получаем список слоёв
            layer_names = list(self.loader.dynamics_channels.keys())
            n_layers = len(layer_names)
            n_files = len(calib_files)
            
            # Очищаем предыдущие привязки
            self.layer_calibration_mapping = {}
            self.loader.per_layer_calib = {}
            
            # Привязываем файлы к слоям
            for i, layer_name in enumerate(layer_names):
                # Если файлов меньше чем слоёв, используем последний файл для остальных
                file_index = min(i, n_files - 1)
                calib_file = calib_files[file_index]
                
                # Загружаем тарировку для слоя
                self.loader.load_calibration_for_layer(str(calib_file), layer_name)
                self.layer_calibration_mapping[layer_name] = str(calib_file)
                
                # Добавляем файл в историю загруженных
                self.loaded_calibration_files.add(str(calib_file))
            
            # Обновляем панель привязок
            self._update_mapping_panel()
            
            # Пересчитываем все слои
            self.root.after(0, lambda: self._finalize_folder_calibration_load(folder, n_files, n_layers))
            
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_folder_calibration_load(self, folder, n_files, n_layers):
        """Финализация загрузки папки с тарировками."""
        try:
            self._update_calib_notebook_for_layer()
            
            self.status_var.set(f"Загружено {n_files} файлов тарировок для {n_layers} слоёв из {folder.name}")
            
            if self._dynamics_file_path:
                self.file_label.configure(
                    text=f"Динамика: {self._dynamics_file_path.name}  |  Тарировки: {folder.name} ({n_files} файлов)")
            else:
                self.file_label.configure(text=f"Тарировки: {folder.name} ({n_files} файлов)")
            
            # Пересчитываем все слои
            self.calculate()
            
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _update_mapping_panel(self):
        """Обновление панели привязок слоёв к тарировкам."""
        # Очищаем предыдущие виджеты
        for widget in self.mapping_content.winfo_children():
            widget.destroy()
        self.mapping_widgets = {}
        
        if not self.layer_calibration_mapping:
            ttk.Label(self.mapping_content, text="Привязки не заданы",
                     font=("Segoe UI", 9, "italic")).pack(padx=8, pady=8)
            return
        
        # Добавляем текущие файлы в историю
        for calib_file in self.layer_calibration_mapping.values():
            if calib_file:
                self.loaded_calibration_files.add(calib_file)
        
        # Используем историю всех загруженных файлов
        loaded_files_list = sorted(list(self.loaded_calibration_files))
        
        # Заголовок
        header_frame = ttk.Frame(self.mapping_content)
        header_frame.pack(fill=tk.X, padx=4, pady=(4, 2))
        
        ttk.Label(header_frame, text="Слой", font=("Segoe UI", 9, "bold"),
                 width=15).pack(side=tk.LEFT, padx=2)
        ttk.Label(header_frame, text="Файл тарировки", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=2)
        
        # Список привязок
        for layer_name, calib_file in self.layer_calibration_mapping.items():
            row_frame = ttk.Frame(self.mapping_content)
            row_frame.pack(fill=tk.X, padx=4, pady=1)
            
            # Имя слоя
            layer_label = ttk.Label(row_frame, text=layer_name, width=15)
            layer_label.pack(side=tk.LEFT, padx=2)
            
            # Имя файла (только имя, без пути)
            file_name = Path(calib_file).name
            file_label = ttk.Label(row_frame, text=file_name, font=("Segoe UI", 8))
            file_label.pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
            
            # Выпадающий список с загруженными файлами
            file_var = tk.StringVar(value=file_name)
            file_combo = ttk.Combobox(row_frame, textvariable=file_var,
                                     values=[Path(f).name for f in loaded_files_list],
                                     state="readonly", width=20, font=("Segoe UI", 9))
            file_combo.pack(side=tk.RIGHT, padx=2)
            
            # Привязываем событие выбора файла
            def on_file_changed(layer=layer_name, combo=file_combo):
                selected_name = combo.get()
                # Находим полный путь по имени файла
                for full_path in loaded_files_list:
                    if Path(full_path).name == selected_name:
                        self._change_layer_calibration_to_file(layer, full_path)
                        break
            
            file_combo.bind("<<ComboboxSelected>>", lambda e, cb=file_combo, ln=layer_name: 
                          on_file_changed(layer=ln, combo=cb))
            
            # Кнопка изменения (загрузить новый файл)
            change_btn = ttk.Button(row_frame, text="Изменить", 
                                   command=lambda ln=layer_name: self._change_layer_calibration(ln),
                                   style="Toolbar.TButton")
            change_btn.pack(side=tk.RIGHT, padx=2)
            
            self.mapping_widgets[layer_name] = (layer_label, file_label, file_combo, change_btn)
    
    def _change_layer_calibration(self, layer_name):
        """Изменение файла тарировки для конкретного слоя."""
        path = filedialog.askopenfilename(
            title=f"Выберите файл тарировки для {layer_name}",
            filetypes=[("Все файлы", "*.csv *.xlsx"), ("CSV файлы", "*.csv"), ("Excel файлы", "*.xlsx")]
        )
        if not path:
            return
        
        self._change_layer_calibration_to_file(layer_name, path)
    
    def _change_layer_calibration_to_file(self, layer_name, calib_file):
        """Смена тарировки слоя на указанный файл."""
        try:
            self.status_var.set(f"Загрузка тарировки для {layer_name}...")
            
            # Добавляем файл в историю загруженных
            self.loaded_calibration_files.add(calib_file)
            
            # Загружаем новую тарировку
            self.loader.load_calibration_for_layer(calib_file, layer_name)
            self.layer_calibration_mapping[layer_name] = calib_file
            
            # Обновляем панель привязок
            self._update_mapping_panel()
            
            # Пересчитываем только этот слой
            if layer_name in self.loader.dynamics_channels:
                self.loader.calculate_single_layer(layer_name)
            
            # Обновляем UI
            self._update_calib_notebook_for_layer()
            self.root.after(0, lambda: self._update_ui_after_layer_calc(layer_name))
            
            self.status_var.set(f"Тарировка для {layer_name} обновлена")
            
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
            self.status_var.set("Ошибка обновления тарировки")

    def load_dynamics_xlsx(self):
        path = filedialog.askopenfilename(
            title="Выберите файл Динамика (XLSX)",
            filetypes=[("Excel файлы", "*.xlsx"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка динамики...")
            
            # Мгновенная загрузка без блокировки UI
            self.loader.load_dynamics_xlsx(path)
            self._dynamics_file_path = Path(path)
            self.loader.per_layer_calib = {}

            if self._file_path is None:
                self._file_path = self._dynamics_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_dynamics_xlsx_load())
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_dynamics_xlsx_load(self):
        """Финализация загрузки XLSX динамики в главном потоке."""
        try:
            self._populate_notebook_tabs(self.source_notebook, self._source_tabs,
                                         self.loader.dynamics_channels, self.loader.dynamics_time)
            self._update_channel_toggles()
            self._draw_raw_chart()

            n_ch = len(self.loader.dynamics_channels)
            src_n = len(self.loader.source_data) if self.loader.source_data is not None else 0
            self.file_label.configure(text=f"Динамика: {self._dynamics_file_path.name}")
            self.status_var.set(f"Загружена динамика: {self._dynamics_file_path.name} ({n_ch} каналов)")

            # Очищаем привязки при загрузке новой динамики
            self.layer_calibration_mapping = {}
            self._update_mapping_panel()

            # Обновляем автоматические диапазоны для пиков после загрузки динамики
            self._update_auto_peak_ranges()

            if self.loader.calib_data is not None:
                self.calculate()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def load_calibration_xlsx(self):
        if not self.loader.dynamics_channels:
            messagebox.showwarning("Внимание", "Сначала загрузите файл Динамики.")
            return
        path = filedialog.askopenfilename(
            title="Выберите файл Тарировка (XLSX)",
            filetypes=[("Excel файлы", "*.xlsx"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка тарировки...")
            
            # Мгновенная загрузка без блокировки UI
            layer_name = self._selected_source_layer
            if not layer_name:
                layer_name = list(self.loader.dynamics_channels.keys())[0]

            self.loader.load_calibration_for_layer(path, layer_name)
            self._calibration_file_path = Path(path)

            if self._file_path is None:
                self._file_path = self._calibration_file_path
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, lambda: self._finalize_calibration_xlsx_load(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_calibration_xlsx_load(self, layer_name):
        """Финализация загрузки XLSX тарировки в главном потоке."""
        try:
            self._update_calib_notebook_for_layer()

            n_loaded = len(self.loader.per_layer_calib)
            n_total = len(self.loader.dynamics_channels)
            self.status_var.set(f"Тарировка загружена для {layer_name} ({n_loaded}/{n_total} слоёв)")

            if self._dynamics_file_path:
                self.file_label.configure(
                    text=f"Динамика: {self._dynamics_file_path.name}  |  Тарировка: {self._calibration_file_path.name}")
            else:
                self.file_label.configure(text=f"Тарировка: {self._calibration_file_path.name}")

            # Расчёт только для конкретного слоя вместо пересчета всех
            if self.loader.dynamics_channels and layer_name in self.loader.dynamics_channels:
                self.loader.calculate_single_layer(layer_name)
            else:
                self.calculate()
            
            # Обновляем интерфейс после расчёта слоя
            self.root.after(0, lambda: self._update_ui_after_layer_calc(layer_name))
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def _reset_dynamics(self):
        self.loader.dynamics_channels = None
        self.loader.dynamics_time = None
        self.loader.source_data = None
        self.loader.result_df = None
        self.loader.result_channels = None
        self.loader.result_channels_raw = None
        self.loader.magnet_position = None
        self.loader.magnet_info = ""
        self.loader.calib_branches = None
        self.loader.trimmed_calib = None
        self.loader._magnet_intersections = {}
        self.loader._magnet_x = None
        self.loader.zero_point = None
        self.loader.auto_zero_point = None
        self.loader.manual_zero_point = None
        self.loader.channel_mins = None
        self.loader.channel_baselines = None
        self._peak_range = None
        self._calib_range_highlights.clear()
        self.loader.per_layer_calib = {}
        self.loader._per_layer_calib_info = {}
        self.loader._per_layer_manual = {}
        self._dynamics_file_path = None

        for t in self._source_tabs.values():
            self.source_notebook.forget(t)
        self._source_tabs.clear()

        self._draw_raw_chart()
        self._draw_magnet_chart()
        self._draw_result_chart()
        self.tree_result.delete(*self.tree_result.get_children())
        self._update_channel_toggles()
        self._clear_peak_chart()
        self._update_calib_selection_panel()

        if self._calibration_file_path:
            self.file_label.configure(text=f"Тарировка: {self._calibration_file_path.name}")
        else:
            self.file_label.configure(text="Файл не загружен")
        self.status_var.set("Динамика сброшена")

    def _reset_calibration(self):
        self.loader.calib_channels = None
        self.loader.calib_disp = None
        self.loader.calib_data = None
        self.loader.per_layer_calib = {}
        self.loader._per_layer_calib_info = {}
        self.loader._per_layer_manual = {}
        self.loader._global_calib_info = {}
        self.loader._global_calib_manual = {}
        self.loader.result_df = None
        self.loader.result_channels = None
        self.loader.magnet_position = None
        self.loader.magnet_info = ""
        self.loader.calib_branches = None
        self.loader.trimmed_calib = None
        self.loader._magnet_intersections = {}
        self.loader._magnet_x = None
        self.loader.zero_point = None
        self.loader.auto_zero_point = None
        self.loader.manual_zero_point = None
        self.loader.channel_mins = None
        self.loader.channel_baselines = None
        self._peak_range = None
        self._calib_range_highlights.clear()
        self._calibration_file_path = None

        for t in self._calib_tabs.values():
            self.calib_notebook.forget(t)
        self._calib_tabs.clear()

        self._draw_disp_chart()
        self._draw_magnet_chart()
        self._draw_result_chart()
        self.tree_result.delete(*self.tree_result.get_children())
        self._update_channel_toggles()
        self._clear_peak_chart()

        if self._dynamics_file_path:
            self.file_label.configure(text=f"Динамика: {self._dynamics_file_path.name}")
        else:
            self.file_label.configure(text="Файл не загружен")
        self.status_var.set("Тарировка сброшена")
        self._update_calib_selection_panel()

    def _clear_all_data(self):
        """Полная очистка всех данных (динамика, тарировка, температуры)."""
        # Сброс динамики
        self._reset_dynamics()
        
        # Дополнительный сброс переменных loader
        self.loader.result_df = None
        self.loader.result_channels = None
        self.loader.result_channels_raw = None
        self.loader.magnet_position = None
        self.loader.magnet_info = ""
        self.loader.zero_point = None
        self.loader.auto_zero_point = None
        self.loader.manual_zero_point = None
        self.loader.channel_mins = None
        self.loader.channel_baselines = None
        self.loader._magnet_intersections = {}
        self.loader._magnet_x = None
        self.loader.dynamics_channels = None
        self.loader.dynamics_time = None
        self.loader.source_data = None
        self.loader.calib_branches = None
        self.loader.trimmed_calib = None
        
        # Сброс тарировки
        self.loader.calib_channels = None
        self.loader.calib_disp = None
        self.loader.calib_data = None
        self.loader.per_layer_calib = {}
        self.loader._per_layer_calib_info = {}
        self.loader._per_layer_manual = {}
        self.loader._global_calib_info = {}
        self.loader._global_calib_manual = {}
        self.loader.calib_branches = None
        self.loader.trimmed_calib = None
        self._calibration_file_path = None
        
        for t in self._calib_tabs.values():
            self.calib_notebook.forget(t)
        self._calib_tabs.clear()
        
        # Сброс температур
        self.loader.temp_data = None
        self.loader.temp_channels = None
        self.loader.temp_time = None
        self._temp_file_path = None
        
        # Очистка дерева температур
        if hasattr(self, 'temp_tree'):
            self.temp_tree.delete(*self.temp_tree.get_children())
        
        # Очистка переключателей каналов температур
        if hasattr(self, 'temp_toggle_frame'):
            for w in self.temp_toggle_frame.winfo_children():
                w.destroy()
        
        # Сброс путей к файлам
        self._file_path = None
        self._dynamics_file_path = None
        self._calibration_file_path = None
        self._temp_file_path = None
        
        # Сброс переменных анализа деформаций
        self.deformation_analyzer = None
        self._deformation_zones = []
        self._current_deformation_zone = 0
        self._deformation_tabs = {}
        
        # Перерисовка всех графиков
        self._draw_raw_chart()
        self._draw_magnet_chart()
        self._draw_result_chart()
        self._draw_disp_chart()
        self._clear_peak_chart()
        
        # Очистка дерева результатов
        self.tree_result.delete(*self.tree_result.get_children())
        
        # Полная очистка и пересоздание содержимого "Выбор тарировки"
        for w in self.calib_sel_inner.winfo_children():
            w.destroy()
        self._calib_sel_widgets.clear()
        ttk.Label(self.calib_sel_inner,
                  text="Загрузите тарировку и выполните расчёт",
                  background=PANEL_BG, foreground="#94a3b8",
                  font=("Segoe UI", 10, "italic")).pack(padx=8, pady=12)
        if hasattr(self, 'calib_sel_info_label'):
            self.calib_sel_info_label.configure(text="")
        
        # Полная очистка и пересоздание вкладки "Анализ деформаций"
        if hasattr(self, 'deformation_notebook'):
            # Удаляем все вкладки
            for tab_id in list(self.deformation_notebook.tabs()):
                self.deformation_notebook.forget(tab_id)
            # Создаем новую вкладку по умолчанию
            default_frame = ttk.Frame(self.deformation_notebook)
            self.deformation_notebook.add(default_frame, text="  Нет данных  ")
            
            # Очищаем всё содержимое deform_inner кроме notebook
            for w in list(self.deform_inner.winfo_children()):
                if w != self.deformation_notebook:
                    w.destroy()
            
            # Сбрасываем ссылку на label статуса, так как он будет уничтожен
            self.deform_status_label = None
            
            # Восстанавливаем панель управления с параметрами
            deform_ctrl_frame = ttk.Frame(self.deform_inner)
            deform_ctrl_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(4, 0))
            ttk.Label(deform_ctrl_frame, text="Скорость, км/ч:").pack(side=tk.LEFT, padx=(15, 5))
            self.deform_speed_var = tk.StringVar(value=str(SPEED_KMH_DEFAULT))
            self.deform_speed_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_speed_var, width=8)
            self.deform_speed_entry.pack(side=tk.LEFT)
            ttk.Label(deform_ctrl_frame, text="Порог, σ:").pack(side=tk.LEFT, padx=(15, 5))
            self.deform_threshold_var = tk.StringVar(value=str(THRESHOLD_SIGMA_DEFAULT))
            self.deform_threshold_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_threshold_var, width=8)
            self.deform_threshold_entry.pack(side=tk.LEFT)
            ttk.Label(deform_ctrl_frame, text="Расстояние между осями, м:").pack(side=tk.LEFT, padx=(15, 5))
            self.deform_axis_distance_var = tk.StringVar(value="2.5")
            self.deform_axis_distance_entry = ttk.Entry(deform_ctrl_frame, textvariable=self.deform_axis_distance_var, width=8)
            self.deform_axis_distance_entry.pack(side=tk.LEFT)
            # Привязываем обработчик изменения расстояния для обновления скорости
            self.deform_axis_distance_var.trace_add("write", self._on_axis_distance_changed)
            
            # Пересоздаем label статуса
            self.deform_status_label = ttk.Label(deform_ctrl_frame, text="", style="Info.TLabel")
            self.deform_status_label.pack(side=tk.LEFT, padx=15)
            
            self.deformation_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        
        # Обновление UI
        self._update_channel_toggles()
        self._update_calib_selection_panel()
        self.file_label.configure(text="Файл не загружен")
        self.status_var.set("Все данные очищены")
        
        # Показываем toast-уведомление
        self._show_toast("Очистка завершена", "Все данные были успешно очищены. Можно загружать новые файлы.", duration_ms=2000)

    def _update_calib_selection_panel(self):
        # Сохраняем текущие выбранные значения перед пересозданием панели
        saved_values = {}
        for layer_name, widgets in self._calib_sel_widgets.items():
            try:
                saved_values[layer_name] = {
                    "sensor": widgets["sensor_var"].get(),
                    "left": float(widgets["left_var"].get().replace(",", ".")),
                    "right": float(widgets["right_var"].get().replace(",", ".")),
                }
            except (ValueError, KeyError):
                pass
        
        for w in self.calib_sel_inner.winfo_children():
            w.destroy()
        self._calib_sel_widgets.clear()

        has_per_layer = bool(self.loader.per_layer_calib)
        has_old_calib = bool(self.loader.calib_channels)

        if not has_per_layer and not has_old_calib:
            ttk.Label(self.calib_sel_inner,
                      text="Загрузите тарировку и выполните расчёт",
                      background=PANEL_BG, foreground="#94a3b8",
                      font=("Segoe UI", 10, "italic")).pack(padx=8, pady=12)
            self.calib_sel_info_label.configure(text="")
            return

        header = ttk.Frame(self.calib_sel_inner)
        header.pack(fill=tk.X, padx=4, pady=(4, 2))
        for col, text, width in [
            (0, "Слой", 90), (1, "Датчик", 110),
            (2, "От, мм", 70), (3, "До, мм", 70), (4, "Режим", 80), (5, "", 8)
        ]:
            ttk.Label(header, text=text, background=PANEL_BG, foreground=ACCENT,
                      font=("Segoe UI", 9, "bold"), width=width).grid(row=0, column=col, padx=2)

        if has_per_layer:
            for layer_name in self.loader.dynamics_channels.keys():
                if layer_name not in self.loader.per_layer_calib:
                    continue
                info = self.loader._per_layer_calib_info.get(layer_name)
                cal = self.loader.per_layer_calib[layer_name]
                sensor_names = list(cal["tug"].keys())
                if not info:
                    auto_range = getattr(self.loader, '_per_layer_auto_range', {}).get(layer_name)
                    auto_sensor = getattr(self.loader, '_per_layer_selected_sensor', {}).get(layer_name)
                    magnet_x = getattr(self.loader, '_per_layer_magnet_x', {}).get(layer_name)
                    if auto_range:
                        auto_left, auto_right = auto_range
                    else:
                        auto_left, auto_right = self.calculator._find_layer_overlap(cal["disp"], cal["tug"])
                    if not auto_sensor or auto_sensor not in sensor_names:
                        auto_sensor = sensor_names[0]
                    info = {
                        "sensor": auto_sensor,
                        "range_left": auto_left,
                        "range_right": auto_right,
                        "auto_sensor": auto_sensor,
                        "auto_range_left": auto_left,
                        "auto_range_right": auto_right,
                        "manual_sensor": False,
                        "manual_range": False,
                        "magnet_x": magnet_x,
                    }
                
                # Восстанавливаем сохранённые значения если они есть
                if layer_name in saved_values:
                    saved = saved_values[layer_name]
                    info["sensor"] = saved["sensor"]
                    info["range_left"] = saved["left"]
                    info["range_right"] = saved["right"]
                
                self._add_calib_sel_row(layer_name, sensor_names, info)
            loaded = len(self.loader.per_layer_calib)
            total = len(self.loader.dynamics_channels)
            self.calib_sel_info_label.configure(
                text=f"Тарировка: {loaded}/{total} слоёв  |  ▬ — выбор на графике")
        else:
            info = self.loader._global_calib_info
            sensor_names = list(self.loader.calib_channels.keys())
            if not info:
                auto_left, auto_right = self.calculator._find_overlap_region()
                info = {
                    "sensor": sensor_names[0] if sensor_names else "",
                    "range_left": auto_left,
                    "range_right": auto_right,
                    "auto_sensor": sensor_names[0] if sensor_names else "",
                    "auto_range_left": auto_left,
                    "auto_range_right": auto_right,
                    "manual_sensor": False,
                    "manual_range": False,
                }
            
            # Восстанавливаем сохранённые значения для глобальной калибровки
            if "Все слои" in saved_values:
                saved = saved_values["Все слои"]
                info["sensor"] = saved["sensor"]
                info["range_left"] = saved["left"]
                info["range_right"] = saved["right"]
            
            self._add_calib_sel_row("Все слои", sensor_names, info, is_global=True)
            self.calib_sel_info_label.configure(text="Общая тарировка  |  ▬ — выбор на графике")

    def _add_calib_sel_row(self, layer_name, sensor_names, info, is_global=False):
        row = ttk.Frame(self.calib_sel_inner)
        row.pack(fill=tk.X, padx=4, pady=3)

        sensor = info.get("sensor", sensor_names[0] if sensor_names else "")
        r_left = info.get("range_left", info.get("auto_range_left", 0))
        r_right = info.get("range_right", info.get("auto_range_right", 0))

        mode_parts = []
        if info.get("manual_sensor"):
            mode_parts.append("датчик")
        if info.get("manual_range"):
            mode_parts.append("диапазон")
        mode_text = "вручную" if mode_parts else "авто"

        ttk.Label(row, text=layer_name, background=PANEL_BG,
                  font=("Segoe UI", 9, "bold"), width=12).grid(row=0, column=0, padx=2, sticky="w")

        sensor_var = tk.StringVar(value=sensor)
        sensor_cb = ttk.Combobox(row, textvariable=sensor_var, values=sensor_names,
                                 state="readonly", width=14, font=("Segoe UI", 9))
        sensor_cb.grid(row=0, column=1, padx=2)

        left_var = tk.StringVar(value=f"{r_left:.1f}")
        left_entry = ttk.Entry(row, textvariable=left_var, width=8, font=("Consolas", 9))
        left_entry.grid(row=0, column=2, padx=2)

        right_var = tk.StringVar(value=f"{r_right:.1f}")
        right_entry = ttk.Entry(row, textvariable=right_var, width=8, font=("Consolas", 9))
        right_entry.grid(row=0, column=3, padx=2)

        auto_sensor = info.get("auto_sensor", sensor)
        auto_left = info.get("auto_range_left", r_left)
        auto_right = info.get("auto_range_right", r_right)
        magnet_x = info.get("magnet_x")
        mag_hint = f"  X={magnet_x:.1f}" if magnet_x is not None and not (isinstance(magnet_x, float) and magnet_x != magnet_x) else ""
        auto_label = ttk.Label(
            row,
            text=f"{mode_text}\n\u2191 {auto_left:.1f}\u2014{auto_right:.1f} \u043c\u043c{mag_hint}",
            background=PANEL_BG, foreground="#64748b", font=("Segoe UI", 8), width=12)
        auto_label.grid(row=0, column=4, padx=2, sticky="w")

        ttk.Button(row, text="▬", width=3, style="ToolbarCsv.TButton",
                   command=lambda ln=layer_name: self._start_calib_range_selection(ln)
                   ).grid(row=0, column=5, padx=2)

        self._calib_sel_widgets[layer_name] = {
            "sensor_var": sensor_var,
            "left_var": left_var,
            "right_var": right_var,
            "auto_label": auto_label,
            "is_global": is_global,
            "auto_sensor": auto_sensor,
            "auto_left": auto_left,
            "auto_right": auto_right,
        }
        
        # Добавляем привязку для обновления метки режима и отложенного пересчёта
        def on_manual_change(*args):
            self._update_calib_row_mode(layer_name)
            # Отменяем предыдущий запланированный пересчёт
            if hasattr(self, '_calib_recalc_timer') and self._calib_recalc_timer is not None:
                self.root.after_cancel(self._calib_recalc_timer)
            # Запускаем новый пересчёт через 500мс
            self._calib_recalc_timer = self.root.after(500, self.calculate)
        
        sensor_var.trace_add("write", on_manual_change)
        left_var.trace_add("write", on_manual_change)
        right_var.trace_add("write", on_manual_change)

    def _update_calib_row_mode(self, layer_name):
        """Обновление метки режима при ручном изменении значений."""
        if layer_name not in self._calib_sel_widgets:
            return
        
        widgets = self._calib_sel_widgets[layer_name]
        auto_sensor = widgets["auto_sensor"]
        auto_left = widgets["auto_left"]
        auto_right = widgets["auto_right"]
        
        sensor = widgets["sensor_var"].get()
        try:
            left = float(widgets["left_var"].get().replace(",", "."))
            right = float(widgets["right_var"].get().replace(",", "."))
        except ValueError:
            return
        
        mode_parts = []
        if sensor != auto_sensor:
            mode_parts.append("датчик")
        if abs(left - auto_left) > 0.01 or abs(right - auto_right) > 0.01:
            mode_parts.append("диапазон")
        
        mode_text = "вручную" if mode_parts else "авто"
        
        # Получаем magnet_x из данных калибровки
        magnet_x = None
        if layer_name in self.loader._per_layer_magnet_x:
            magnet_x = self.loader._per_layer_magnet_x.get(layer_name)
        mag_hint = f"  X={magnet_x:.1f}" if magnet_x is not None and not (isinstance(magnet_x, float) and magnet_x != magnet_x) else ""
        
        widgets["auto_label"].configure(
            text=f"{mode_text}\n\u2191 {auto_left:.1f}\u2014{auto_right:.1f} \u043c\u043c{mag_hint}"
        )

    def _apply_calib_selection(self):
        if not self._calib_sel_widgets:
            return
        try:
            for layer_name, widgets in self._calib_sel_widgets.items():
                sensor = widgets["sensor_var"].get()
                left = float(widgets["left_var"].get().replace(",", "."))
                right = float(widgets["right_var"].get().replace(",", "."))
                self._calib_range_highlights[layer_name] = (left, right)

                auto_sensor = widgets["auto_sensor"]
                auto_left = widgets["auto_left"]
                auto_right = widgets["auto_right"]

                if widgets["is_global"]:
                    manual = {}
                    if sensor != auto_sensor:
                        manual["sensor"] = sensor
                    if abs(left - auto_left) > 0.01:
                        manual["range_left"] = left
                    if abs(right - auto_right) > 0.01:
                        manual["range_right"] = right
                    self.loader._global_calib_manual = manual
                else:
                    manual_sensor = sensor if sensor != auto_sensor else None
                    manual_left = left if abs(left - auto_left) > 0.01 else None
                    manual_right = right if abs(right - auto_right) > 0.01 else None
                    if manual_sensor or manual_left is not None or manual_right is not None:
                        self.loader.set_layer_manual(
                            layer_name,
                            sensor=manual_sensor,
                            range_left=manual_left,
                            range_right=manual_right,
                        )
                    else:
                        self.loader.clear_layer_manual(layer_name)

            self.calculate()
            self.status_var.set("Настройки тарировки применены")
        except ValueError:
            messagebox.showerror("Ошибка", "Проверьте числовые значения диапазона (мм)")

    def _disconnect_calib_range_handlers(self):
        for attr in ('_calib_range_press_id', '_calib_range_release_id'):
            cid = getattr(self, attr, None)
            if cid is not None:
                try:
                    self.disp_canvas.mpl_disconnect(cid)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._calib_range_selection_active = False

    def _disconnect_peak_handlers(self):
        for attr in ('_peak_press_id', '_peak_release_id'):
            cid = getattr(self, attr, None)
            if cid is not None:
                try:
                    self.result_canvas.mpl_disconnect(cid)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._peak_selection_active = False

    def _reset_calib_manual(self):
        self.loader._per_layer_manual.clear()
        self.loader._global_calib_manual.clear()
        self._calib_range_highlights.clear()
        if self.loader.source_data is not None and (
                self.loader.per_layer_calib or self.loader.calib_channels):
            self.calculate()
            self.status_var.set("Ручные настройки тарировки сброшены")

    def _get_calib_range_target(self):
        if self.loader.per_layer_calib:
            layer = self._selected_source_layer
            if not layer or layer not in self.loader.per_layer_calib:
                layers = [ln for ln in self.loader.dynamics_channels
                          if ln in self.loader.per_layer_calib]
                if not layers:
                    return None
                layer = layers[0]
            return layer
        if self.loader.calib_channels:
            return "Все слои"
        return None

    def _start_calib_range_selection(self, layer_name=None):
        target = layer_name or self._get_calib_range_target()
        if not target:
            messagebox.showinfo("Информация", "Сначала загрузите тарировку")
            return

        self._disconnect_calib_range_handlers()
        self._calib_range_target = target
        self._calib_range_selection_active = True
        self._calib_range_selection_start = None

        self.raw_notebook.select(self.tab_disp)

        if self._calib_range_selection_rect is not None:
            self._calib_range_selection_rect.remove()
            self._calib_range_selection_rect = None

        self._draw_disp_chart(draw_magnet=False)

        self._calib_range_press_id = self.disp_canvas.mpl_connect(
            'button_press_event', self._on_calib_range_press)
        self._calib_range_release_id = self.disp_canvas.mpl_connect(
            'button_release_event', self._on_calib_range_release)
        self.status_var.set(
            f"Выберите диапазон на графике тарировки для «{target}» (кликните и перетащите)")

    def _on_calib_range_press(self, event):
        if not self._calib_range_selection_active:
            return
        if event.inaxes != self.disp_ax:
            self._disconnect_calib_range_handlers()
            return
        self._calib_range_selection_start = event.xdata
        if self._calib_range_selection_rect is not None:
            self._calib_range_selection_rect.remove()
            self._calib_range_selection_rect = None
            self.disp_canvas.draw()

    def _on_calib_range_release(self, event):
        if not self._calib_range_selection_active:
            return
        if event.inaxes != self.disp_ax or self._calib_range_selection_start is None:
            return

        x_start = self._calib_range_selection_start
        x_end = event.xdata
        if x_start > x_end:
            x_start, x_end = x_end, x_start
        if abs(x_end - x_start) < 0.1:
            return

        self._calib_range_selection_rect = self.disp_ax.axvspan(
            x_start, x_end, alpha=0.25, color='#fbbf24', zorder=0)
        self.disp_canvas.draw()

        self.disp_canvas.mpl_disconnect(self._calib_range_press_id)
        self.disp_canvas.mpl_disconnect(self._calib_range_release_id)
        self._calib_range_press_id = None
        self._calib_range_release_id = None
        self._calib_range_selection_active = False
        self._calib_range_selection_rect = None

        target = self._calib_range_target
        if target and target in self._calib_sel_widgets:
            widgets = self._calib_sel_widgets[target]
            widgets["left_var"].set(f"{x_start:.1f}")
            widgets["right_var"].set(f"{x_end:.1f}")

        self._calib_range_highlights[target] = (x_start, x_end)
        self.status_var.set(f"Диапазон «{target}»: {x_start:.1f} — {x_end:.1f} мм")
        self.root.after(50, self._apply_calib_selection)

    def calculate(self):
        if self._calculating:
            return
        has_per_layer = bool(self.loader.per_layer_calib)
        has_old_calib = self.loader.calib_data is not None

        if self.loader.source_data is None:
            return
        if not has_per_layer and not has_old_calib:
            return

        self._calculating = True
        
        # Запускаем вычисления в фоновом потоке для неблокирующего UI
        import threading
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        num_layers = len(self.loader.per_layer_calib) if hasattr(self.loader, 'per_layer_calib') and self.loader.per_layer_calib else 0
        
        # Сбрасываем прогрессбар перед началом расчёта
        self.calc_progress_var.set(0)
        self.calc_progress_label.configure(text="")
        
        # Показываем toast о начале расчета
        main_toast_id = None
        if has_per_layer and num_layers > 0:
            main_toast_id = self._show_toast(
                "Расчет перемещений",
                f"Запуск расчета для {num_layers} слоёв...",
                progress=0,
                duration_ms=0  # Не закрывать автоматически
            )
        
        def do_calculate():
            try:
                if has_per_layer:
                    # Расчёт магнита и перемещений уже выполняется в отдельных потоках внутри Calculator
                    # Добавляем callback для обновления прогресса по слоям
                    self.loader.calculate_per_layer_magnet()
                    self.loader.calculate_per_layer_with_progress(
                        progress_callback=lambda layer, total: self._update_layer_progress(
                            main_toast_id, layer, total
                        )
                    )
                else:
                    self.loader.calculate()
                return True
            except Exception as e:
                raise e
        
        def on_complete(result):
            try:
                # Обновляем toast о завершении
                if main_toast_id is not None:
                    self._update_toast_progress(main_toast_id, 100)
                    self.root.after(1000, lambda: self._close_toast(main_toast_id))
                
                # Скрываем прогрессбар после завершения
                self.calc_progress_var.set(100)
                self.calc_progress_label.configure(text="")
                
                self._populate_tree(self.tree_result, self.loader.result_df)
                self._update_channel_toggles()
                self._draw_result_chart()
                self._draw_disp_chart(draw_magnet=False)
                self._draw_magnet_chart()
                self._update_calib_selection_panel()

                if self.loader.auto_zero_point is not None:
                    if self.loader.manual_zero_point is None:
                        pass  # Removed manual zero var usage

                # Обновляем автоматические диапазоны для пиков после расчёта
                self._update_auto_peak_ranges()

                if self._peak_range is not None:
                    self._calculate_and_draw_peaks(*self._peak_range)

                n = len(self.loader.result_df)
                mn = self.loader.result_df.iloc[:, 1].min()
                mx = self.loader.result_df.iloc[:, 1].max()

                src_n = len(self.loader.source_data) if self.loader.source_data is not None else 0
                cal_n = len(self.loader.calib_data) if self.loader.calib_data is not None else 0
                mag = self.loader.magnet_info
                n_ch = len(self.loader.result_channels) if self.loader.result_channels else 1
                self.stats_var.set(f"Каналов: {n_ch}  |  Результат: {n} точек  |  {mn} — {mx} мм  |  {mag}")
                self.status_var.set("Расчёт завершён")
            except Exception as e:
                messagebox.showerror("Ошибка расчёта", str(e))
                self.status_var.set("Ошибка расчёта")
                self.calc_progress_var.set(0)
                self.calc_progress_label.configure(text="")
                if main_toast_id is not None:
                    self._close_toast(main_toast_id)
            finally:
                self._calculating = False
        
        def on_error(error):
            messagebox.showerror("Ошибка расчёта", str(error))
            self.status_var.set("Ошибка расчёта")
            self._calculating = False
            self.calc_progress_var.set(0)
            self.calc_progress_label.configure(text="")
            if main_toast_id is not None:
                self._close_toast(main_toast_id)
        
        def task_wrapper():
            try:
                result = do_calculate()
                self.root.after(0, lambda: on_complete(result))
            except Exception as e:
                error_msg = str(e)
                self.root.after(0, lambda msg=error_msg: on_error(msg))
        
        thread = threading.Thread(target=task_wrapper, daemon=True)
        thread.start()
    
    def _update_layer_progress(self, toast_id, completed_layer, total_layers):
        """Обновляет прогресс toast при завершении расчета слоя."""
        if toast_id is None:
            return
        progress = int((completed_layer / total_layers) * 100) if total_layers > 0 else 0
        self._update_toast_progress(toast_id, progress)
        self.calc_progress_label.configure(text=f"Слой {completed_layer}/{total_layers}")
        self.calc_progress_var.set(progress)

    def _draw_result_chart(self):
        self.result_ax.clear()
        self.result_ax.set_title("Перемещение от времени")

        # График "Перемещение от времени" должен показывать сырые данные (без центрирования)
        # Проверяем, что dynamics_time существует и не пустой перед использованием
        has_time_data = (hasattr(self.loader, 'dynamics_time') and 
                         self.loader.dynamics_time is not None and 
                         len(self.loader.dynamics_time) > 0)
        
        if hasattr(self.loader, 'result_channels_raw') and self.loader.result_channels_raw and has_time_data:
            visible_any = False
            # Сортируем слои по порядку
            sorted_layers = _sort_layer_names(list(self.loader.result_channels_raw.keys()))
            for ch_name in sorted_layers:
                ch_data = self.loader.result_channels_raw[ch_name]
                visible = True
                if hasattr(self, '_result_vars') and ch_name in self._result_vars:
                    visible = self._result_vars[ch_name].get()
                if visible and ch_data is not None and len(ch_data) > 0:
                    # Проверяем на NaN и Inf
                    valid_mask = np.isfinite(ch_data) & np.isfinite(self.loader.dynamics_time)
                    if np.any(valid_mask):
                        time_clean = self.loader.dynamics_time[valid_mask]
                        data_clean = ch_data[valid_mask]
                        color = _get_layer_color(ch_name, sorted_layers)
                        self.result_ax.plot(time_clean, data_clean,
                                            linewidth=0.6, color=color, label=ch_name, rasterized=True)
                        visible_any = True
            if visible_any:
                self.result_ax.legend(loc="upper right", fontsize=8)
            self.result_ax.set_xlabel("Время, мсек")
            self.result_ax.set_ylabel("Перемещение, мм")
        elif self.loader.result_df is not None and not self.loader.result_df.empty:
            # Проверяем на NaN и Inf
            time_data = self.loader.result_df["Время, мсек"].values
            disp_data = self.loader.result_df["Перемещение, мм"].values
            valid_mask = np.isfinite(time_data) & np.isfinite(disp_data)
            if np.any(valid_mask):
                self.result_ax.plot(time_data[valid_mask], disp_data[valid_mask],
                                    linewidth=0.6, color="#2196F3", rasterized=True)
                self.result_ax.set_xlabel("Время, мсек")
                self.result_ax.set_ylabel("Перемещение, мм")
            else:
                self.result_ax.text(0.5, 0.5, "Нет валидных данных (все значения NaN)",
                                    ha="center", va="center", transform=self.result_ax.transAxes,
                                    fontsize=12, color="#94a3b8")
        else:
            self.result_ax.text(0.5, 0.5, "Нет данных",
                                ha="center", va="center", transform=self.result_ax.transAxes,
                                fontsize=12, color="#94a3b8")
        
        self.result_ax.grid(True, alpha=0.2)
        self.result_fig.tight_layout()
        self.result_canvas.draw()

    def _on_result_motion(self, event):
        tk_canvas = self.result_canvas.get_tk_widget()
        tk_canvas.delete("crosshair")
        if event.inaxes != self.result_ax or event.xdata is None:
            return
        x, y = event.xdata, event.ydata
        px = event.x
        py = self.result_fig.bbox.height - event.y
        w = tk_canvas.winfo_width()
        h = tk_canvas.winfo_height()
        tk_canvas.create_line(px, 0, px, h, fill='#aaaaaa', dash=(4, 4), tags="crosshair")
        tk_canvas.create_line(0, py, w, py, fill='#aaaaaa', dash=(4, 4), tags="crosshair")
        tk_canvas.create_rectangle(px - 28, 1, px + 28, 17,
                                    fill='#ffffcc', outline='#aaaaaa', tags="crosshair")
        tk_canvas.create_text(px, 9, text=f"{x:.3f}", fill='#333333',
                               font=("Segoe UI", 8), tags="crosshair")
        tk_canvas.create_rectangle(w - 68, py - 9, w - 2, py + 9,
                                    fill='#ffffcc', outline='#aaaaaa', tags="crosshair")
        tk_canvas.create_text(w - 5, py, text=f"{y:.3f}", fill='#333333',
                               font=("Segoe UI", 8), anchor='e', tags="crosshair")

    def _on_result_leave(self, event):
        self.result_canvas.get_tk_widget().delete("crosshair")

    # === Deformation analysis methods ===

    def _analyze_deformations(self):
        """Анализ послойных деформаций с использованием данных перемещения от времени."""
        # Проверяем существование виджета статуса перед использованием
        if not hasattr(self, 'deform_status_label') or self.deform_status_label is None:
            return
            
        # Показываем пользователю, что анализ начался
        self.status_var.set("Выполнение анализа деформаций...")
        self.deform_status_label.configure(text="Анализ...")
        self.root.update_idletasks()  # Обновляем UI перед началом расчёта
        
        # Проверяем наличие данных: используем result_channels_raw или result_channels
        has_data = False
        if hasattr(self.loader, 'result_channels_raw') and self.loader.result_channels_raw:
            has_data = True
            print(f"[DEBUG] Используем result_channels_raw: {list(self.loader.result_channels_raw.keys())}")
        elif self.loader.result_channels:
            has_data = True
            print(f"[DEBUG] Используем result_channels: {list(self.loader.result_channels.keys())}")
            
        if not has_data or self.loader.dynamics_time is None:
            messagebox.showinfo("Информация", 
                "Сначала загрузите данные динамики и тарировки,\n"
                "затем выполните расчёт для получения данных перемещения.\n\n"
                f"Текущее состояние:\n"
                f"- dynamics_time: {'есть' if self.loader.dynamics_time is not None else 'нет'}\n"
                f"- result_channels_raw: {'есть' if hasattr(self.loader, 'result_channels_raw') and self.loader.result_channels_raw else 'нет'}\n"
                f"- result_channels: {'есть' if self.loader.result_channels else 'нет'}")
            self.status_var.set("Анализ не выполнен: нет данных")
            self.deform_status_label.configure(text="Нет данных для анализа")
            return
        
        try:
            speed_kmh = float(self.deform_speed_var.get())
            threshold_sigma = float(self.deform_threshold_var.get())
        except ValueError:
            messagebox.showerror("Ошибка", "Неверный формат скорости или порога")
            return
        
        # Подготовка данных: время и перемещения по слоям
        time_ms = self.loader.dynamics_time
        
        # Используем result_channels_raw если есть, иначе result_channels
        if hasattr(self.loader, 'result_channels_raw') and self.loader.result_channels_raw:
            channels_data = self.loader.result_channels_raw
        else:
            channels_data = self.loader.result_channels
            
        # Сортируем имена слоёв в правильном порядке
        layer_names = _sort_layer_names(list(channels_data.keys()))
        
        # Собираем данные по слоям в массив (в отсортированном порядке)
        data_list = []
        for ch_name in layer_names:
            ch_data = channels_data[ch_name]
            data_list.append(ch_data)
        
        data = np.column_stack(data_list)
        
        # Создание анализатора
        print(f"[DEBUG] Создание DeformationAnalyzer: time_ms len={len(time_ms)}, data shape={data.shape}, layers={layer_names}")
        self.deformation_analyzer = DeformationAnalyzer(time_ms, data, layer_names)
        
        # Поиск участков деформаций
        print(f"[DEBUG] Поиск участков с порогом σ={threshold_sigma}")
        zones = self.deformation_analyzer.find_zones(threshold_sigma=threshold_sigma)
        # Сохраняем индексы автоматических зон (не сами кортежи)
        self._deformation_zones = list(range(len(zones))) if zones else []
        print(f"[DEBUG] Найдено участков: {len(zones) if zones else 0}")
        
        if not zones:
            self.deform_status_label.configure(text="Участки деформаций не найдены")
            messagebox.showinfo("Результат", 
                               f"Участки деформаций не найдены.\n"
                               f"Данные: время={len(time_ms)} точек, слои={len(layer_names)}\n"
                               f"Попробуйте уменьшить порог σ (текущий: {threshold_sigma}).")
            self.status_var.set("Анализ завершён: участки не найдены")
            return
        
        # Создание вкладок для каждого участка
        print(f"[DEBUG] Построение вкладок для {len(zones)} участков")
        self._build_deformation_tabs(speed_kmh)
        
        self.deform_status_label.configure(
            text=f"Найдено участков: {len(zones)}")
        self.status_var.set(f"Анализ деформаций завершён: {len(zones)} участков")

    def _build_deformation_tabs(self, speed_kmh):
        """Создание вкладок для каждого участка деформации."""
        # Очищаем старые вкладки
        while self.deformation_notebook.index("end") != 0:
            self.deformation_notebook.forget(0)
        self._deformation_tabs.clear()
        
        if not self._deformation_zones:
            default_frame = ttk.Frame(self.deformation_notebook)
            self.deformation_notebook.add(default_frame, text="  Нет данных  ")
            lbl = ttk.Label(default_frame, text="Нет данных для отображения",
                           background=PANEL_BG, foreground="#94a3b8",
                           font=("Segoe UI", 10, "italic"))
            lbl.pack(expand=True)
            self._deformation_tabs["Нет данных"] = default_frame
            return
        
        # Создаем первую вкладку с полным графиком всех данных
        full_chart_frame = ttk.Frame(self.deformation_notebook)
        self.deformation_notebook.add(full_chart_frame, text="  Весь график  ")
        
        # Построение полного графика
        try:
            self._populate_full_deformation_chart(full_chart_frame, speed_kmh)
        except Exception as e:
            print(f"[ERROR] Ошибка при построении полного графика: {e}")
            import traceback
            traceback.print_exc()
            lbl = ttk.Label(full_chart_frame, text=f"Ошибка построения графика:\n{e}",
                           foreground="red")
            lbl.pack(expand=True)
        
        # Создаем вкладки для каждого участка
        print(f"[DEBUG] Создание {len(self._deformation_zones)} вкладок")
        for i, zone_data in enumerate(self._deformation_zones):
            frame = ttk.Frame(self.deformation_notebook)
            tab_name = f"Участок {i + 1}"
            self.deformation_notebook.add(frame, text=f"  {tab_name}  ")
            
            # Вычисляем результаты для участка
            try:
                # Проверяем, является ли это ручным участком (словарь) или автоматическим (индекс)
                if isinstance(zone_data, dict):
                    # Ручной участок - данные уже в zone_data
                    result = zone_data
                    print(f"[DEBUG] Участок {i+1}: ручной участок, keys={list(result.keys())}")
                else:
                    # Автоматический участок - получаем через zone_result
                    zone_idx = zone_data
                    result = self.deformation_analyzer.zone_result(zone_idx, speed_kmh)
                    print(f"[DEBUG] Участок {i+1}: автоматический, result keys={list(result.keys())}")
                
                self._deformation_tabs[tab_name] = (i, result, frame)
                
                # Добавляем информацию об участке
                self._populate_deformation_tab(frame, result, i, speed_kmh)
            except Exception as e:
                print(f"[ERROR] Ошибка при построении вкладки {tab_name}: {e}")
                import traceback
                traceback.print_exc()
                lbl = ttk.Label(frame, text=f"Ошибка построения графика:\n{e}",
                               foreground="red")
                lbl.pack(expand=True)
                self._deformation_tabs[tab_name] = (i, None, frame)
        
        # Выбираем первую вкладку
        if self._deformation_zones:
            try:
                # Получаем первый элемент - может быть индексом или словарём
                first_zone = self._deformation_zones[0]
                if isinstance(first_zone, dict):
                    first_result = first_zone
                else:
                    first_result = self.deformation_analyzer.zone_result(first_zone, speed_kmh)
                self._current_deformation_zone = 0
            except Exception as e:
                print(f"[ERROR] Ошибка при получении первого результата: {e}")

    def _populate_full_deformation_chart(self, parent, speed_kmh):
        """Построение полного графика деформаций по всем данным."""
        # Верхняя панель с информацией
        info_frame = ttk.Frame(parent)
        info_frame.pack(fill=tk.X, padx=4, pady=4)
        
        info_label = ttk.Label(info_frame, 
                               text="Полный график деформаций по всем данным",
                               font=("Segoe UI", 10, "bold"),
                               foreground="#2563eb")
        info_label.pack(side=tk.LEFT, padx=4)
        
        # Кнопка добавления участка вручную
        manual_zone_btn = ttk.Button(info_frame, text="✚ Добавить участок", 
                                     style="Toolbar.TButton",
                                     command=self._start_manual_zone_selection)
        manual_zone_btn.pack(side=tk.RIGHT, padx=4)
        
        # График - занимает основное пространство
        chart_frame = ttk.Frame(parent)
        chart_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        
        fig = Figure(figsize=(10, 6), dpi=100)
        ax = fig.add_subplot(111)
        
        # Используем все данные из анализатора
        time_ms = self.deformation_analyzer.time
        data = self.deformation_analyzer.data
        layer_names = self.deformation_analyzer.layer_names
        
        # Вычисляем скорость для перевода времени в расстояние
        try:
            speed_ms = speed_kmh / 3.6
        except (ValueError, TypeError):
            speed_ms = SPEED_KMH_DEFAULT / 3.6
        
        # Переводим время в расстояние (метры)
        x = (time_ms - time_ms[0]) / 1000.0 * speed_ms
        
        # Центрируем данные относительно глобального базового уровня
        if self.deformation_analyzer.global_baseline is None:
            self.deformation_analyzer.prepare()
        
        base = self.deformation_analyzer.global_baseline
        defs_centered = data - base
        
        # Построение графиков для каждого слоя (переворачиваем знак для правильной ориентации)
        # Сортируем слои по порядку
        sorted_layer_names = _sort_layer_names(layer_names)
        for layer_name in sorted_layer_names:
            # Находим индекс слоя в исходном массиве
            layer_idx = list(layer_names).index(layer_name)
            color = _get_layer_color(layer_name, sorted_layer_names)
            ax.plot(x, -defs_centered[:, layer_idx], linewidth=1.2, color=color, label=layer_name, alpha=0.8)
        
        ax.set_xlabel("Путь, м")
        ax.set_ylabel("Деформация, мм")
        ax.set_title("Деформации по слоям (полный график)")
        ax.legend(loc="upper right", fontsize=8)
        ax.grid(True, alpha=0.3)
        
        # Добавляем вертикальные линии для найденных участков деформаций
        for zone_idx, (s, e) in enumerate(self.deformation_analyzer.zones):
            zone_x_start = x[s]
            zone_x_end = x[e]
            ax.axvspan(zone_x_start, zone_x_end, alpha=0.15, color='red', 
                      label=f'Участок {zone_idx + 1}' if zone_idx == 0 else "")
        
        fig.tight_layout()
        
        canvas = FigureCanvasTkAgg(fig, master=chart_frame)
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # Сохраняем canvas и ax для использования при выборе участка вручную
        self.full_deform_canvas = canvas
        self.full_deform_ax = ax
        
        # Toolbar для графика
        toolbar = NavigationToolbar2Tk(canvas, chart_frame)
        toolbar.update()
        toolbar.pack_forget()  # Скрываем тулбар по умолчанию
        
        # Подключаем обработчики событий для интерактивности
        canvas.mpl_connect("motion_notify_event", self._on_full_chart_motion)
        
        # Панель со статистикой под графиком
        stats_frame = ttk.LabelFrame(parent, text=" Статистика по полному графику ")
        stats_frame.pack(fill=tk.X, padx=4, pady=4)
        
        # Находим максимальные значения по каждому слою
        max_values = np.max(np.abs(defs_centered), axis=0)
        max_indices = np.argmax(np.abs(defs_centered), axis=0)
        
        stats_text = ""
        for i in range(self.deformation_analyzer.n_layers):
            layer_name = layer_names[i]
            max_val = max_values[i]
            max_x = x[max_indices[i]]
            stats_text += f"{layer_name}: макс. {max_val:.4f} мм на пути {max_x:.2f} м\n"
        
        stats_text += f"\nВсего найдено участков деформаций: {len(self.deformation_analyzer.zones)}"
        
        stats_label = ttk.Label(stats_frame, text=stats_text,
                               font=("Consolas", 9), justify=tk.LEFT)
        stats_label.pack(padx=4, pady=4)

    def _on_full_chart_motion(self, event):
        """Обработка движения мыши над полным графиком."""
        # Можно добавить отображение значений под курсором
        pass

    def _populate_deformation_tab(self, frame, result, zone_idx, speed_kmh):
        """Заполнение вкладки данными об участке."""
        # График деформаций - занимает всё пространство
        chart_frame = ttk.Frame(frame)
        chart_frame.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)
        
        fig = Figure(figsize=(8, 5), dpi=100)
        ax = fig.add_subplot(111)
        
        x = result['x']
        defs = result['defs']
        
        # Построение графиков для каждого слоя (переворачиваем знак для правильной ориентации)
        for i in range(self.deformation_analyzer.n_layers):
            layer_name = self.deformation_analyzer.layer_names[i]
            color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
            ax.plot(x, -defs[:, i], linewidth=1.5, color=color, label=layer_name)
        
        ax.set_xlabel("Путь, м")
        ax.set_ylabel("Деформация, мм")
        ax.set_title(f"Деформации по слоям (участок {zone_idx + 1})")
        ax.legend(loc="upper right", fontsize=8)
        ax.grid(True, alpha=0.3)
        
        # Добавляем вертикальную линию курсора
        cursor_line = ax.axvline(
            result['largest_x'],
            color="blue",
            linestyle=":",
            linewidth=1.2,
            alpha=0.8,
            visible=False
        )
        
        cursor_points, = ax.plot(
            [], [],
            "o",
            color="black",
            markersize=4,
            visible=False
        )
        
        fig.tight_layout()
        
        canvas = FigureCanvasTkAgg(fig, master=chart_frame)
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # Toolbar для графика
        toolbar = NavigationToolbar2Tk(canvas, chart_frame)
        toolbar.update()
        toolbar.pack_forget()  # Скрываем тулбар по умолчанию
        
        # Сохраняем ссылки на элементы для интерактивности
        tab_data = {
            "canvas": canvas,
            "fig": fig,
            "ax": ax,
            "vline": cursor_line,
            "cursor_pts": cursor_points,
            "x": x,
            "defs": -defs,  # Перевёрнутые значения для отображения
            "time": result['time'],
            "frozen": False,
            "info_labels": {}
        }
        
        # Подключаем обработчики событий
        canvas.mpl_connect(
            "motion_notify_event",
            lambda event, zidx=zone_idx: self._on_deformation_motion(event, zidx)
        )
        canvas.mpl_connect(
            "button_press_event",
            lambda event, zidx=zone_idx: self._on_deformation_click(event, zidx)
        )
        
        # Сохраняем данные вкладки
        self._deformation_tabs[f"Участок {zone_idx + 1}"] = (zone_idx, result, frame, tab_data)
        
        # Верхняя панель с информацией (добавляем после графика)
        info_frame = ttk.Frame(frame)
        info_frame.pack(fill=tk.X, padx=4, pady=4)
        
        info_text = (
            f"Участок {zone_idx + 1}\n"
            f"Время: {result['t_start']:.2f} — {result['t_end']:.2f} мс\n"
            f"Длительность: {result['duration_ms']:.2f} мс\n"
            f"Путь: {result['x_start']:.3f} — {result['x_end']:.3f} м\n"
            f"Макс. слой: {self.deformation_analyzer.layer_names[result['largest_layer']]}\n"
            f"Макс. значение: {result['largest_value']:.4f} мм"
        )
        
        info_label = ttk.Label(info_frame, text=info_text, 
                               font=("Consolas", 9), justify=tk.LEFT)
        info_label.pack(side=tk.LEFT, padx=4, pady=4)
        
        # Правая панель со значениями ΔY
        delta_frame = ttk.LabelFrame(info_frame, text=" ΔY между слоями ")
        delta_frame.pack(side=tk.RIGHT, padx=4, pady=4)
        
        delta_texts = []
        for i in range(len(result['delta_y_at_largest'])):
            layer1 = self.deformation_analyzer.layer_names[i]
            layer2 = self.deformation_analyzer.layer_names[i + 1]
            delta = result['delta_y_at_largest'][i]
            delta_texts.append(f"{layer1}→{layer2}: {delta:+.4f} мм")
        
        delta_label = ttk.Label(delta_frame, text="\n".join(delta_texts),
                                font=("Consolas", 9), justify=tk.LEFT)
        delta_label.pack(padx=4, pady=4)
        
        # Панель со значениями ΔY под курсором
        cursor_delta_frame = ttk.LabelFrame(info_frame, text=" ΔY под курсором ")
        cursor_delta_frame.pack(side=tk.RIGHT, padx=4, pady=4)
        
        cursor_delta_lbl = ttk.Label(cursor_delta_frame, text="—",
                                     font=("Consolas", 9), justify=tk.LEFT)
        cursor_delta_lbl.pack(padx=4, pady=4)
        
        # Сохраняем ссылку на label для обновления
        tab_data["cursor_delta_label"] = cursor_delta_lbl
        
        # Панель с текущими значениями под курсором
        cursor_panel = ttk.LabelFrame(frame, text=" Значения под курсором ")
        cursor_panel.pack(fill=tk.X, padx=4, pady=4)
        
        cursor_info_frame = ttk.Frame(cursor_panel)
        cursor_info_frame.pack(fill=tk.X, padx=4, pady=4)
        
        # Время и расстояние
        time_lbl = ttk.Label(cursor_info_frame, text=f"Время: — мс", 
                            font=("Consolas", 9))
        time_lbl.pack(side=tk.LEFT, padx=10)
        
        dist_lbl = ttk.Label(cursor_info_frame, text=f"Расстояние: — м", 
                            font=("Consolas", 9))
        dist_lbl.pack(side=tk.LEFT, padx=10)
        
        # Значения по слоям
        values_frame = ttk.Frame(cursor_info_frame)
        values_frame.pack(side=tk.RIGHT)
        
        layer_labels = []
        for i in range(self.deformation_analyzer.n_layers):
            lbl = ttk.Label(values_frame, text=f"—", 
                           font=("Consolas", 9), foreground=CHANNEL_COLORS[i])
            lbl.pack(side=tk.LEFT, padx=5)
            layer_labels.append(lbl)
        
        tab_data["info_labels"] = {
            "time": time_lbl,
            "dist": dist_lbl,
            "layers": layer_labels
        }
        
        # Кнопка для построения статического графика тренда
        trend_btn_frame = ttk.Frame(frame)
        trend_btn_frame.pack(fill=tk.X, padx=4, pady=(4, 0))

        trend_btn = ttk.Button(trend_btn_frame, text="📊 Построить график тренда (весь участок)",
                              style="Toolbar.TButton",
                              command=lambda zidx=zone_idx: self._build_trend_chart(zidx, None))
        trend_btn.pack(side=tk.LEFT, padx=4, pady=2)

        trend_select_btn = ttk.Button(trend_btn_frame, text="🖱 Выбрать диапазон для тренда",
                                     style="ToolbarCsv.TButton",
                                     command=lambda zidx=zone_idx: self._start_trend_selection(zidx))
        trend_select_btn.pack(side=tk.LEFT, padx=4, pady=2)

        trend_info = ttk.Label(trend_btn_frame,
                              text="График тренда: |Слой 1| + Слой 6 (скользящее среднее за 2 периода)",
                              font=("Segoe UI", 9), foreground="#64748b")
        trend_info.pack(side=tk.LEFT, padx=10)

        # Панель с пиковыми значениями и расчётом скорости
        peak_frame = ttk.LabelFrame(frame, text=" Пиковые значения и скорость ")
        peak_frame.pack(fill=tk.X, padx=4, pady=4)
        
        # Информация о временах пиков для расчёта скорости (только для самого нижнего слоя)
        if result['first_two_peak_times'] and result['first_two_peak_times'][0] is not None:
            t1 = result['first_two_peak_times'][0]
            t2 = result['first_two_peak_times'][1]
            if t2 is not None:
                # Получаем значения амплитуд пиков из данных
                bottom_layer_idx = self.deformation_analyzer.n_layers - 1
                s = result['start_idx']
                e = result['end_idx']
                zone_def = result['defs']
                zone_time = result['time']
                
                # Находим индексы пиков в зоне
                idx1 = np.where(zone_time == t1)[0][0]
                idx2 = np.where(zone_time == t2)[0][0]
                
                # Значения амплитуд (до переворота знака, оригинальные центрированные данные)
                v1 = zone_def[idx1, bottom_layer_idx]
                v2 = zone_def[idx2, bottom_layer_idx]
                
                # Вывод информации о пиках
                peaks_info_label = ttk.Label(peak_frame, 
                    text=f"Пик 1: {t1:.1f} мс ({v1:.6f} мм)  |  Пик 2: {t2:.1f} мс ({v2:.6f} мм)",
                    font=("Consolas", 9), foreground="#2563eb")
                peaks_info_label.pack(padx=4, pady=2)
                
                dt = t2 - t1  # мс
                try:
                    axis_distance = float(self.deform_axis_distance_var.get())
                except ValueError:
                    axis_distance = 2.5
                
                if dt > 0:
                    calc_speed = axis_distance / (dt / 1000.0) * 3.6  # км/ч
                    speed_info = f"Δt между пиками: {dt:.1f} мс → V={calc_speed:.1f} км/ч"
                    speed_label = ttk.Label(peak_frame, text=speed_info,
                                           font=("Consolas", 9, "bold"), foreground="#059669")
                    speed_label.pack(padx=4, pady=2)
                    
                    # Сохраняем ссылку на label для обновления при изменении расстояния
                    tab_data["speed_label"] = speed_label
                    tab_data["speed_info_base"] = (t1, t2, v1, v2)
                else:
                    speed_label = ttk.Label(peak_frame, text=f"Δt между пиками: {dt:.1f} мс (некорректное значение)",
                                           font=("Consolas", 8), foreground="#dc2626")
                    speed_label.pack(padx=4, pady=2)
            else:
                speed_label = ttk.Label(peak_frame, text="Второй пик не найден",
                                       font=("Consolas", 8), foreground="#6b7280")
                speed_label.pack(padx=4, pady=2)
        else:
            speed_label = ttk.Label(peak_frame, text="Пики не найдены для расчёта скорости",
                                   font=("Consolas", 8), foreground="#6b7280")
            speed_label.pack(padx=4, pady=2)

    def _on_deformation_tab_changed(self, event):
        """Обработчик переключения вкладок участков деформации."""
        try:
            tab_name = self.deformation_notebook.tab(
                self.deformation_notebook.select(), "text").strip()
            if tab_name in self._deformation_tabs:
                data = self._deformation_tabs[tab_name]
                zone_idx = data[0]
                self._current_deformation_zone = zone_idx
                # Сбрасываем заморозку при переключении вкладки
                if len(data) > 3:
                    tab_data = data[3]
                    tab_data["frozen"] = False
                    # Показываем линию на максимальном пике
                    self._update_deformation_cursor(zone_idx, tab_data["x"][len(tab_data["x"])//2])
        except Exception:
            pass
    
    def _on_deformation_motion(self, event, zone_idx):
        """Обработка движения мыши над графиком деформаций."""
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return
        
        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return
        
        tab_data = data[3]
        
        # Если заморожено - не обновляем
        if tab_data.get("frozen", False):
            return
        
        # Проверяем что курсор над осями
        if event.inaxes != tab_data["ax"] or event.xdata is None:
            tab_data["vline"].set_visible(False)
            tab_data["cursor_pts"].set_visible(False)
            tab_data["canvas"].draw_idle()
            return
        
        self._update_deformation_cursor(zone_idx, float(event.xdata))
    
    def _on_deformation_click(self, event, zone_idx):
        """Обработка клика по графику деформаций (фиксация/разморозка курсора)."""
        if event.button != 1:  # Только левая кнопка
            return
        
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return
        
        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return
        
        tab_data = data[3]
        
        if event.inaxes != tab_data["ax"]:
            return
        
        # Переключаем состояние заморозки
        tab_data["frozen"] = not tab_data["frozen"]
        
        if tab_data["frozen"]:
            self.status_var.set("🔒 Курсор зафиксирован")
        else:
            self.status_var.set("Курсор свободен")
        
        # Обновляем позицию если есть данные
        if event.xdata is not None:
            self._update_deformation_cursor(zone_idx, float(event.xdata))
    
    def _update_deformation_cursor(self, zone_idx, x_val):
        """Обновление позиции курсора на графике деформаций."""
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return
        
        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return
        
        tab_data = data[3]
        result = data[1]
        
        x = tab_data["x"]
        defs = tab_data["defs"]
        time_arr = tab_data["time"]
        
        if len(x) == 0:
            return
        
        # Находим ближайший индекс
        idx = int(np.clip(np.searchsorted(x, x_val), 0, len(x) - 1))
        
        xv = float(x[idx])
        vals = defs[idx, :]
        
        # Обновляем вертикальную линию
        tab_data["vline"].set_xdata([xv, xv])
        tab_data["vline"].set_visible(True)
        
        # Обновляем точки на кривых
        tab_data["cursor_pts"].set_data([xv] * len(vals), vals)
        tab_data["cursor_pts"].set_visible(True)
        
        # Перерисовываем график
        tab_data["canvas"].draw_idle()
        
        # Обновляем панель с информацией
        info_labels = tab_data.get("info_labels", {})
        if info_labels:
            time_lbl = info_labels.get("time")
            dist_lbl = info_labels.get("dist")
            layer_labels = info_labels.get("layers", [])
            
            if time_lbl:
                time_lbl.config(text=f"Время: {time_arr[idx]:.0f} мс")
            if dist_lbl:
                dist_lbl.config(text=f"Расстояние: {xv:.3f} м")
            
            for i, lbl in enumerate(layer_labels):
                if i < len(vals):
                    lbl.config(text=f"{vals[i]:+.3f}")
        
        # Обновляем панель с ΔY под курсором
        cursor_delta_lbl = tab_data.get("cursor_delta_label")
        if cursor_delta_lbl and self.deformation_analyzer:
            delta_texts = []
            for i in range(self.deformation_analyzer.n_layers - 1):
                if i < len(vals) and (i + 1) < len(vals):
                    delta = vals[i] - vals[i + 1]
                    layer1 = self.deformation_analyzer.layer_names[i]
                    layer2 = self.deformation_analyzer.layer_names[i + 1]
                    delta_texts.append(f"{layer1}→{layer2}: {delta:+.4f} мм")
            if delta_texts:
                cursor_delta_lbl.config(text="\n".join(delta_texts))

    def _on_axis_distance_changed(self, *args):
        """Обработчик изменения расстояния между осями - обновляет расчёт скорости."""
        try:
            axis_distance = float(self.deform_axis_distance_var.get())
        except ValueError:
            return

        # Обновляем скорость на всех вкладках
        for tab_name, data in self._deformation_tabs.items():
            if not isinstance(data, tuple) or len(data) <= 3:
                continue

            tab_data = data[3]
            result = data[1]

            # Проверяем наличие данных о пиках
            if result['first_two_peak_times'][0] is None:
                continue

            t1 = result['first_two_peak_times'][0]
            t2 = result['first_two_peak_times'][1]

            if t2 is None:
                continue

            dt = t2 - t1  # мс
            if dt > 0:
                calc_speed = axis_distance / (dt / 1000.0) * 3.6  # км/ч
                speed_info = f"Δt между пиками: {dt:.1f} мс → V={calc_speed:.1f} км/ч"

                speed_label = tab_data.get("speed_label")
                if speed_label:
                    speed_label.config(text=speed_info)

    def _build_trend_chart(self, zone_idx, x_range=None, method="polynomial", poly_degree=3, 
                          moving_avg_window=2, peak_sum_mode=False):
        """Построение статического графика тренда для участка деформации.

        Args:
            zone_idx: Индекс участка деформации
            x_range: Кортеж (x_start, x_end) для ограничения диапазона, или None для всего участка
            method: Метод сглаживания - "moving_average" или "polynomial"
            poly_degree: Степень полинома (по умолчанию 3)
            moving_avg_window: Размер окна для скользящего среднего (по умолчанию 2)
            peak_sum_mode: Если True, пик = |Слой1| + |Слой6|, иначе старая формула
        """
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            messagebox.showinfo("Информация", "Данные участка не найдены")
            return

        data = self._deformation_tabs[tab_name]
        if len(data) <= 1:
            messagebox.showinfo("Информация", "Недостаточно данных для построения тренда")
            return

        result = data[1]

        # Проверяем наличие необходимых слоёв (слой 1 и слой 6)
        n_layers = self.deformation_analyzer.n_layers
        if n_layers < 6:
            messagebox.showwarning("Внимание",
                f"Недостаточно слоёв для построения тренда.\n"
                f"Требуется минимум 6 слоёв, доступно: {n_layers}")
            return

        # Получаем данные участка
        x = result['x']  # путь в метрах
        defs = result['defs']  # деформации по слоям

        # Если указан диапазон x_range, фильтруем данные
        if x_range is not None:
            x_start, x_end = x_range
            mask = (x >= x_start) & (x <= x_end)
            x = x[mask]
            defs = defs[mask, :]

            if len(x) == 0:
                messagebox.showwarning("Внимание", "В выбранном диапазоне нет данных")
                return

        # Вычисляем функцию тренда: |Слой 1| + |Слой 6|
        # Находим участок с наибольшим пиком только для 6 слоя
        # Из 1 слоя берём значения в тех же точках, что и пик 6 слоя
        # Индексы: Слой 1 = индекс 0, Слой 6 = индекс 5
        layer1_data = defs[:, 0]  # первый слой
        layer6_data = defs[:, 5]  # шестой слой
        
        # Отладочный вывод диапазона значений
        print(f"[DEBUG TREND] Слой 1: min={np.min(layer1_data):.6f}, max={np.max(layer1_data):.6f}, mean={np.mean(layer1_data):.6f}")
        print(f"[DEBUG TREND] Слой 6: min={np.min(layer6_data):.6f}, max={np.max(layer6_data):.6f}, mean={np.mean(layer6_data):.6f}")
        print(f"[DEBUG TREND] |Слой 1|: min={np.min(np.abs(layer1_data)):.6f}, max={np.max(np.abs(layer1_data)):.6f}")
        print(f"[DEBUG TREND] |Слой 6|: min={np.min(np.abs(layer6_data)):.6f}, max={np.max(np.abs(layer6_data)):.6f}")
        print(f"[DEBUG TREND] Сумма |Слой1| + |Слой6|: min={np.min(np.abs(layer1_data) + np.abs(layer6_data)):.6f}, max={np.max(np.abs(layer1_data) + np.abs(layer6_data)):.6f}")

        def find_peak_region(data):
            """Находит участок от начала роста до окончания спада наибольшего пика."""
            # Находим индекс максимума
            peak_idx = np.argmax(np.abs(data))

            # Ищем начало роста (движемся назад от пика)
            start_idx = peak_idx
            threshold = np.abs(data[peak_idx]) * 0.1  # 10% от пикового значения

            for i in range(peak_idx - 1, -1, -1):
                if np.abs(data[i]) < threshold:
                    start_idx = i + 1
                    break
                start_idx = i

            # Ищем окончание спада (движемся вперёд от пика)
            end_idx = peak_idx
            for i in range(peak_idx + 1, len(data)):
                if np.abs(data[i]) < threshold:
                    end_idx = i - 1
                    break
                end_idx = i

            return start_idx, end_idx, peak_idx

        # Находим участок пика только для 6 слоя
        layer6_start, layer6_end, layer6_peak = find_peak_region(layer6_data)

        # Для 1 слоя используем те же самые индексы (синхронно с 6 слоем)
        layer1_start = layer6_start
        layer1_end = layer6_end
        layer1_peak = layer6_peak  # Та же точка, что и пик 6 слоя

        # Получаем деформацию первого слоя в точке пика шестого слоя
        layer1_at_peak = layer1_data[layer6_peak]

        # Создаём два массива тренда:
        # 1. trend_data - для левого графика (только участок пика)
        # 2. trend_data_calculated - для правого графика (ВСЕ точки: |Слой1| + |Слой6|)
        trend_data = np.zeros_like(x)
        trend_data_calculated = np.zeros_like(x)

        # Запоминаем исходные пики для замены после сглаживания
        original_peak_value = 0.0
        original_peak_calc_value = 0.0

        # Для каждой точки проверяем, входит ли она в участок пика 6 слоя
        for i in range(len(x)):
            # Левый график: только участок пика
            if layer6_start <= i <= layer6_end:
                trend_data[i] = np.abs(layer6_data[i]) + np.abs(layer1_data[i])
            
            # Правый график: ВСЕ точки суммируются
            trend_data_calculated[i] = np.abs(layer1_data[i]) + np.abs(layer6_data[i])
        
        # Запоминаем исходные пиковые значения
        original_peak_value = np.max(trend_data)
        original_peak_calc_value = np.max(trend_data_calculated)
        
        print(f"[DEBUG TREND] Участок пика 6 слоя: индексы [{layer6_start}:{layer6_end}] из {len(x)} точек")
        print(f"[DEBUG TREND] Левый график (только пик): ненулевых точек={np.sum(trend_data != 0)}, max={original_peak_value:.6f}")
        print(f"[DEBUG TREND] Правый график (все точки): ненулевых точек={np.sum(trend_data_calculated != 0)}, max={original_peak_calc_value:.6f}")

        # Применяем полиномиальную аппроксимацию к расчетному тренду
        # для построения графика с приведенным пиком (правый график)
        trend_fit_calculated = np.zeros_like(trend_data_calculated)
        
        # Проверяем есть ли достаточно точек для полинома
        if len(x) > poly_degree:
            # Строим полином
            coeffs_calc = np.polyfit(x, trend_data_calculated, poly_degree)
            poly_func_calc = np.poly1d(coeffs_calc)
            poly_values = poly_func_calc(x)
            
            # Находим максимумы: полинома и исходных данных
            poly_max = np.max(poly_values)
            real_max = np.max(trend_data_calculated)
            
            # Вычисляем коэффициент масштабирования
            if poly_max > 0:
                scale_factor = real_max / poly_max
            else:
                scale_factor = 1.0
            
            # Применяем масштабирование ко ВСЕМ точкам полинома
            trend_fit_calculated = poly_values * scale_factor
            
            print(f"[DEBUG TREND] Полином: max={poly_max:.6f}, Реальный: max={real_max:.6f}, Коэффициент: {scale_factor:.6f}")
        else:
            trend_fit_calculated = trend_data_calculated.copy()

        # Применяем выбранный метод сглаживания ко второму графику
        if method == "moving_average":
            # Скользящее среднее за заданное окно
            window_size = moving_avg_window

            if len(x) >= window_size:
                trend_fit = np.zeros_like(trend_data)
                trend_fit[0] = trend_data[0]

                for i in range(1, len(trend_data)):
                    if i < window_size:
                        trend_fit[i] = np.mean(trend_data[:i+1])
                    else:
                        trend_fit[i] = np.mean(trend_data[i-window_size+1:i+1])
            else:
                trend_fit = trend_data

            method_name = f"Скользящее среднее за {window_size} периода"
        else:  # polynomial
            # Полиномиальная аппроксимация
            # Используем только ненулевые значения для построения полинома
            mask_nonzero = trend_data != 0
            if np.sum(mask_nonzero) > poly_degree:  # Минимум (степень+1) точек для полинома
                x_nonzero = x[mask_nonzero]
                y_nonzero = trend_data[mask_nonzero]

                # Полином заданной степени
                coeffs = np.polyfit(x_nonzero, y_nonzero, poly_degree)
                poly_func = np.poly1d(coeffs)

                # Применяем полином ко всем точкам
                trend_fit = np.zeros_like(trend_data)
                trend_fit[mask_nonzero] = poly_func(x_nonzero)

                method_name = f"Полином {poly_degree} степени"
            else:
                # Если недостаточно точек, используем скользящее среднее
                trend_fit = trend_data.copy()
                method_name = "Исходные данные (недостаточно точек для полинома)"

        # Вычисляем коэффициент детерминации R² для оценки качества сглаживания
        if len(trend_data[trend_data != 0]) > 0:
            # R² только для ненулевых значений
            mask = trend_data != 0
            if np.sum(mask) > 1:
                ss_res = np.sum((trend_data[mask] - trend_fit[mask]) ** 2)
                ss_tot = np.sum((trend_data[mask] - np.mean(trend_data[mask])) ** 2)
                r_squared = 1 - (ss_res / ss_tot) if ss_tot != 0 else 1.0
            else:
                r_squared = 1.0
        else:
            r_squared = 1.0

        # Создаём новое окно для статического графика
        trend_window = tk.Toplevel(self.root)
        trend_window.title(f"Статический график тренда - Участок {zone_idx + 1}")
        trend_window.geometry("1400x900")
        
        # Создаём главный фрейм с прокруткой
        main_canvas = tk.Canvas(trend_window)
        main_scrollbar = ttk.Scrollbar(trend_window, orient="vertical", command=main_canvas.yview)
        scrollable_frame = ttk.Frame(main_canvas)
        
        scrollable_frame.bind(
            "<Configure>",
            lambda e: main_canvas.configure(scrollregion=main_canvas.bbox("all"))
        )
        
        main_canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        main_canvas.configure(yscrollcommand=main_scrollbar.set)
        
        main_canvas.pack(side="left", fill="both", expand=True)
        main_scrollbar.pack(side="right", fill="y")

        # Панель выбора метода (сверху)
        method_frame = ttk.Frame(scrollable_frame)
        method_frame.pack(fill=tk.X, padx=8, pady=(8, 4))

        # Первая строка: метод сглаживания и галочка пикового режима
        method_row1 = ttk.Frame(method_frame)
        method_row1.pack(fill=tk.X, pady=2)

        ttk.Label(method_row1, text="Метод сглаживания:",
                  font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(4, 8))

        # Устанавливаем отображаемые названия
        method_display = {
            "polynomial": "Полином",
            "moving_average": "Скользящая средняя"
        }

        # Обратное отображение для преобразования выбранного значения
        method_display_reverse = {v: k for k, v in method_display.items()}

        method_var = tk.StringVar(value=method)
        method_combo = ttk.Combobox(method_row1, textvariable=method_var,
                                     values=list(method_display.values()),
                                     state="readonly", width=20)
        method_combo.pack(side=tk.LEFT, padx=4)
        method_combo.set(method_display[method])

        # Убрали галочку для режима пикового значения - теперь два графика строятся по-разному

        # Вторая строка: параметры полинома
        method_row2 = ttk.Frame(method_frame)
        method_row2.pack(fill=tk.X, pady=2)

        ttk.Label(method_row2, text="Степень полинома:",
                  font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(4, 8))

        poly_degree_var = tk.IntVar(value=poly_degree)
        poly_degree_spin = ttk.Spinbox(method_row2, from_=1, to=10, width=8,
                                       textvariable=poly_degree_var)
        poly_degree_spin.pack(side=tk.LEFT, padx=4)

        ttk.Label(method_row2, text="Окно скользящей средней:",
                  font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(16, 8))

        moving_avg_var = tk.IntVar(value=moving_avg_window)
        moving_avg_spin = ttk.Spinbox(method_row2, from_=2, to=20, width=8,
                                      textvariable=moving_avg_var)
        moving_avg_spin.pack(side=tk.LEFT, padx=4)

        # Кнопка пересчета
        def on_recalculate():
            # Получаем выбранные значения ДО закрытия окна
            selected_display = method_combo.get()
            selected_method = method_display_reverse.get(selected_display, "polynomial")
            new_poly_degree = poly_degree_var.get()
            new_moving_avg_window = moving_avg_var.get()

            # Закрываем окно
            trend_window.destroy()

            # Строим новый график с выбранными параметрами
            self._build_trend_chart(zone_idx, x_range, selected_method, 
                                   new_poly_degree, new_moving_avg_window, peak_sum_mode)

        recalc_btn = ttk.Button(method_row2, text="Пересчитать",
                                style="Toolbar.TButton",
                                command=on_recalculate)
        recalc_btn.pack(side=tk.LEFT, padx=16)

        # Фрейм для графика (ограничиваем высоту до 70% окна)
        chart_frame = ttk.Frame(scrollable_frame)
        chart_frame.pack(fill=tk.X, padx=8, pady=4)

        # Создание графика с двумя подграфиками (1 строка, 2 столбца)
        # Высота графика = 70% от высоты окна (900 * 0.7 / 100 dpi)
        fig = Figure(figsize=(14, 6.3), dpi=100)
        
        # Левый график - со сглаженным пиком
        ax1 = fig.add_subplot(121)
        
        # Находим индекс пика в сглаженных данных
        peak_idx_smooth = np.argmax(trend_fit)
        peak_x_smooth = x[peak_idx_smooth]
        peak_y_smooth = trend_fit[peak_idx_smooth]

        # Построение сглаженной линии тренда
        ax1.plot(x, trend_fit, '-', color='#2563eb', linewidth=2.5,
                label=f'{method_name} (пик: {peak_y_smooth:.3f} мм)')

        ax1.set_xlabel("Путь, м", fontsize=11)
        ax1.set_ylabel("Тренд, мм", fontsize=11)
        ax1.set_title("График со сглаженным пиком", fontsize=12, fontweight='bold')
        ax1.legend(loc="best", fontsize=9)
        ax1.grid(True, alpha=0.3)
        ax1.invert_yaxis()

        # Вычисляем площади для левого графика
        left_mask_smooth = x <= peak_x_smooth
        if np.sum(left_mask_smooth) > 1:
            x_left_smooth = x[left_mask_smooth]
            y_left_smooth = trend_fit[left_mask_smooth]
            try:
                area_left_smooth = np.trapezoid(y_left_smooth, x_left_smooth)
            except AttributeError:
                area_left_smooth = np.trapz(y_left_smooth, x_left_smooth)
        else:
            area_left_smooth = 0.0

        right_mask_smooth = x >= peak_x_smooth
        if np.sum(right_mask_smooth) > 1:
            x_right_smooth = x[right_mask_smooth]
            y_right_smooth = trend_fit[right_mask_smooth]
            try:
                area_right_smooth = np.trapezoid(y_right_smooth, x_right_smooth)
            except AttributeError:
                area_right_smooth = np.trapz(y_right_smooth, x_right_smooth)
        else:
            area_right_smooth = 0.0

        # Закрашиваем области на левом графике
        ax1.fill_between(x[left_mask_smooth], 0, trend_fit[left_mask_smooth],
                        alpha=0.2, color='#10b981', label=f'Площадь слева: {area_left_smooth:.4f}')
        ax1.fill_between(x[right_mask_smooth], 0, trend_fit[right_mask_smooth],
                        alpha=0.2, color='#f59e0b', label=f'Площадь справа: {area_right_smooth:.4f}')
        
        # Правый график - с расчетным приведенным пиком (|Слой1| + |Слой6|)
        ax2 = fig.add_subplot(122)
        
        # Находим пик в расчетных данных
        peak_idx_calc = np.argmax(trend_fit_calculated)
        peak_x_calc = x[peak_idx_calc]
        peak_y_calc = trend_fit_calculated[peak_idx_calc]
        
        # Строим притянутый полином расчетных данных
        ax2.plot(x, trend_fit_calculated, '-', color='#dc2626', linewidth=2.5,
                label=f'Полином {poly_degree} ст. (притянутый, пик: {peak_y_calc:.3f} мм)')
        
        ax2.set_xlabel("Путь, м", fontsize=11)
        ax2.set_ylabel("Тренд, мм", fontsize=11)
        ax2.set_title("График с расчетным приведенным пиком", fontsize=12, fontweight='bold')
        ax2.legend(loc="best", fontsize=9)
        ax2.grid(True, alpha=0.3)
        ax2.invert_yaxis()

        # Вычисляем площади для правого графика
        left_mask_calc = x <= peak_x_calc
        if np.sum(left_mask_calc) > 1:
            x_left_calc = x[left_mask_calc]
            y_left_calc = trend_fit_calculated[left_mask_calc]
            try:
                area_left_calc = np.trapezoid(y_left_calc, x_left_calc)
            except AttributeError:
                area_left_calc = np.trapz(y_left_calc, x_left_calc)
        else:
            area_left_calc = 0.0

        right_mask_calc = x >= peak_x_calc
        if np.sum(right_mask_calc) > 1:
            x_right_calc = x[right_mask_calc]
            y_right_calc = trend_fit_calculated[right_mask_calc]
            try:
                area_right_calc = np.trapezoid(y_right_calc, x_right_calc)
            except AttributeError:
                area_right_calc = np.trapz(y_right_calc, x_right_calc)
        else:
            area_right_calc = 0.0

        # Закрашиваем области на правом графике
        ax2.fill_between(x[left_mask_calc], 0, trend_fit_calculated[left_mask_calc],
                        alpha=0.2, color='#10b981', label=f'Площадь слева: {area_left_calc:.4f}')
        ax2.fill_between(x[right_mask_calc], 0, trend_fit_calculated[right_mask_calc],
                        alpha=0.2, color='#f59e0b', label=f'Площадь справа: {area_right_calc:.4f}')

        fig.tight_layout()

        # Добавляем canvas (не растягиваем)
        canvas = FigureCanvasTkAgg(fig, master=chart_frame)
        canvas.get_tk_widget().pack(fill=tk.X, expand=False)

        # Toolbar для графика
        toolbar_frame = ttk.Frame(scrollable_frame)
        toolbar_frame.pack(fill=tk.X, padx=8, pady=(0, 8))

        toolbar = NavigationToolbar2Tk(canvas, toolbar_frame)
        toolbar.update()

        # Панель с информацией о тренде
        info_frame = ttk.LabelFrame(scrollable_frame, text=" Информация о тренде ")
        info_frame.pack(fill=tk.X, padx=8, pady=(0, 8))

        # Вычисляем статистику тренда
        trend_min = np.min(trend_fit)
        trend_max = np.max(trend_fit)
        trend_mean = np.mean(trend_fit)
        trend_std = np.std(trend_fit)

        # Информация о методе сглаживания
        range_info = ""
        if x_range is not None:
            range_info = f"\nВыбранный диапазон: {x_range[0]:.3f} — {x_range[1]:.3f} м\n"

        # Общая площадь под кривой для сглаженного графика
        total_area_smooth = area_left_smooth + area_right_smooth
        
        # Общая площадь для приведенного графика
        total_area_calc = area_left_calc + area_right_calc

        info_text = (
            f"Метод: {method_name}\n"
            f"Коэффициент детерминации: R² = {r_squared:.6f}\n\n"
            f"Сглаженный график:\n"
            f"  Пик: x = {peak_x_smooth:.3f} м, y = {peak_y_smooth:.3f} мм\n"
            f"  Площадь слева: {area_left_smooth:.6f} мм·м\n"
            f"  Площадь справа: {area_right_smooth:.6f} мм·м\n"
            f"  Общая площадь: {total_area_smooth:.6f} мм·м\n"
            f"  Соотношение (Л/П): {area_left_smooth/area_right_smooth:.3f}\n\n" if area_right_smooth > 0 else f"  Общая площадь: {total_area_smooth:.6f} мм·м\n\n"
            f"Приведенный график:\n"
            f"  Пик: x = {peak_x_calc:.3f} м, y = {peak_y_calc:.3f} мм\n"
            f"  Площадь слева: {area_left_calc:.6f} мм·м\n"
            f"  Площадь справа: {area_right_calc:.6f} мм·м\n"
            f"  Общая площадь: {total_area_calc:.6f} мм·м\n"
            f"  Соотношение (Л/П): {area_left_calc/area_right_calc:.3f}\n\n" if area_right_calc > 0 else f"  Общая площадь: {total_area_calc:.6f} мм·м\n\n"
            f"Статистика сглаженного тренда:\n"
            f"  Минимум: {trend_min:.6f} мм\n"
            f"  Максимум: {trend_max:.6f} мм\n"
            f"  Среднее: {trend_mean:.6f} мм\n"
            f"  Ст. откл.: {trend_std:.6f} мм\n\n"
            f"Участок пика (Слой 6):\n"
            f"  Точки: {layer6_start}-{layer6_end} (пик в {layer6_peak})\n\n"
            f"Исходный участок: {result['x_start']:.3f} — {result['x_end']:.3f} м"
        )

        info_label = ttk.Label(info_frame, text=info_text,
                              font=("Consolas", 9), justify=tk.LEFT)
        info_label.pack(padx=8, pady=8)

        # Кнопка закрытия
        close_btn = ttk.Button(scrollable_frame, text="Закрыть",
                              command=trend_window.destroy,
                              style="ToolbarClear.TButton")
        close_btn.pack(pady=(0, 8))

        canvas.draw()

        self.status_var.set(f"Построен статический график тренда для участка {zone_idx + 1}")

    def _start_trend_selection(self, zone_idx):
        """Начало выбора диапазона для построения тренда."""
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            messagebox.showinfo("Информация", "Данные участка не найдены")
            return

        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            messagebox.showinfo("Информация", "Недостаточно данных для выбора диапазона")
            return

        tab_data = data[3]

        # Отключаем предыдущие обработчики выбора диапазона
        self._disconnect_trend_selection_handlers()

        # Устанавливаем флаг активного выбора
        self._trend_selection_active = True
        self._trend_selection_zone_idx = zone_idx
        self._trend_selection_start = None
        self._trend_selection_rect = None

        # Подключаем обработчики событий для выбора диапазона
        canvas = tab_data["canvas"]
        self._trend_press_id = canvas.mpl_connect('button_press_event', self._on_trend_selection_press)
        self._trend_release_id = canvas.mpl_connect('button_release_event', self._on_trend_selection_release)

        self.status_var.set("Выберите диапазон на графике для построения тренда (кликните и перетащите)")

    def _on_trend_selection_press(self, event):
        """Обработчик нажатия мыши для выбора диапазона тренда."""
        if not self._trend_selection_active:
            return

        zone_idx = self._trend_selection_zone_idx
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return

        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return

        tab_data = data[3]
        ax = tab_data["ax"]

        if event.inaxes != ax:
            return

        self._trend_selection_start = event.xdata

        # Удаляем предыдущий прямоугольник выделения
        if self._trend_selection_rect is not None:
            self._trend_selection_rect.remove()
            self._trend_selection_rect = None
            tab_data["canvas"].draw()

        # Подключаем обработчик движения мыши для отображения выделения в реальном времени
        self._trend_motion_id = tab_data["canvas"].mpl_connect('motion_notify_event', self._on_trend_selection_motion)

    def _on_trend_selection_motion(self, event):
        """Обработчик движения мыши во время выбора диапазона - показывает выделение в реальном времени."""
        if not self._trend_selection_active or self._trend_selection_start is None:
            return

        zone_idx = self._trend_selection_zone_idx
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return

        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return

        tab_data = data[3]
        ax = tab_data["ax"]

        if event.inaxes != ax or event.xdata is None:
            return

        # Удаляем предыдущий временный прямоугольник
        if self._trend_selection_rect is not None:
            self._trend_selection_rect.remove()

        # Рисуем новый прямоугольник от начальной точки до текущей позиции курсора
        x_start = self._trend_selection_start
        x_end = event.xdata

        self._trend_selection_rect = ax.axvspan(
            x_start, x_end, alpha=0.3, color='#fbbf24', zorder=0)
        tab_data["canvas"].draw_idle()

    def _on_trend_selection_release(self, event):
        """Обработчик отпускания мыши для завершения выбора диапазона тренда."""
        if not self._trend_selection_active:
            return

        zone_idx = self._trend_selection_zone_idx
        tab_name = f"Участок {zone_idx + 1}"
        if tab_name not in self._deformation_tabs:
            return

        data = self._deformation_tabs[tab_name]
        if len(data) <= 3:
            return

        tab_data = data[3]
        ax = tab_data["ax"]

        # Отключаем обработчик движения мыши
        if hasattr(self, '_trend_motion_id') and self._trend_motion_id is not None:
            tab_data["canvas"].mpl_disconnect(self._trend_motion_id)
            self._trend_motion_id = None

        if event.inaxes != ax or self._trend_selection_start is None:
            # Удаляем выделение если отпустили вне графика
            if self._trend_selection_rect is not None:
                self._trend_selection_rect.remove()
                self._trend_selection_rect = None
                tab_data["canvas"].draw()
            return

        x_start = self._trend_selection_start
        x_end = event.xdata

        # Меняем местами, если выбрано справа налево
        if x_start > x_end:
            x_start, x_end = x_end, x_start

        # Проверяем минимальную ширину диапазона
        if abs(x_end - x_start) < 0.01:
            self.status_var.set("Диапазон слишком мал, попробуйте снова")
            # Удаляем выделение
            if self._trend_selection_rect is not None:
                self._trend_selection_rect.remove()
                self._trend_selection_rect = None
                tab_data["canvas"].draw()
            return

        # Обновляем прямоугольник выделения с финальными координатами
        # Удаляем прямоугольник выделения до построения графика
        if self._trend_selection_rect is not None:
            try:
                self._trend_selection_rect.remove()
                self._trend_selection_rect = None
                tab_data["canvas"].draw()
            except:
                pass

        # Отключаем обработчики
        self._disconnect_trend_selection_handlers()
        self._trend_selection_active = False

        # Строим график тренда для выбранного диапазона
        self._build_trend_chart(zone_idx, (x_start, x_end))

        self.status_var.set(f"Построен график тренда для диапазона {x_start:.3f} — {x_end:.3f} м")

    def _disconnect_trend_selection_handlers(self):
        """Отключение обработчиков выбора диапазона для тренда."""
        if hasattr(self, '_trend_press_id') and self._trend_press_id is not None:
            # Находим canvas из активной вкладки
            if hasattr(self, '_trend_selection_zone_idx'):
                zone_idx = self._trend_selection_zone_idx
                tab_name = f"Участок {zone_idx + 1}"
                if tab_name in self._deformation_tabs:
                    data = self._deformation_tabs[tab_name]
                    if len(data) > 3:
                        tab_data = data[3]
                        canvas = tab_data["canvas"]
                        try:
                            canvas.mpl_disconnect(self._trend_press_id)
                            canvas.mpl_disconnect(self._trend_release_id)
                        except:
                            pass
            self._trend_press_id = None
            self._trend_release_id = None

        self._trend_selection_active = False

    def _start_manual_zone_selection(self):
        """Начало выбора участка вручную на графике деформаций."""
        # Проверяем наличие анализатора и данных
        if not hasattr(self, 'deformation_analyzer') or self.deformation_analyzer is None:
            messagebox.showinfo("Информация", "Загрузите данные и выполните анализ деформаций")
            return
        
        # Проверяем наличие графика "Весь график"
        if not hasattr(self, 'full_deform_canvas') or self.full_deform_canvas is None:
            messagebox.showinfo("Информация", "График анализа деформаций не построен")
            return
        
        # Отключаем предыдущие обработчики, если они были
        self._disconnect_manual_zone_handlers()

        # Устанавливаем флаг активного выбора
        self._manual_zone_selection_active = True
        self._manual_zone_selection_start = None
        self._manual_zone_selection_rect = None

        # Подключаем обработчики событий для выбора участка
        self._manual_zone_press_id = self.full_deform_canvas.mpl_connect(
            'button_press_event', self._on_manual_zone_press)
        self._manual_zone_release_id = self.full_deform_canvas.mpl_connect(
            'button_release_event', self._on_manual_zone_release)

        self.status_var.set("Выберите участок на графике деформаций (кликните и перетащите)")

    def _on_manual_zone_press(self, event):
        """Обработчик нажатия мыши для выбора участка."""
        if not self._manual_zone_selection_active:
            return

        if event.inaxes != self.full_deform_ax:
            return

        self._manual_zone_selection_start = event.xdata

        # Удаляем предыдущий прямоугольник выделения
        if self._manual_zone_selection_rect is not None:
            self._manual_zone_selection_rect.remove()
            self._manual_zone_selection_rect = None
            self.full_deform_canvas.draw()

        # Подключаем обработчик движения мыши
        self._manual_zone_motion_id = self.full_deform_canvas.mpl_connect(
            'motion_notify_event', self._on_manual_zone_motion)

    def _on_manual_zone_motion(self, event):
        """Обработчик движения мыши - показывает выделение."""
        if not self._manual_zone_selection_active or self._manual_zone_selection_start is None:
            return

        if event.inaxes != self.full_deform_ax or event.xdata is None:
            return

        # Удаляем предыдущий временный прямоугольник
        if self._manual_zone_selection_rect is not None:
            self._manual_zone_selection_rect.remove()

        # Рисуем новый прямоугольник от начальной точки до текущей позиции курсора
        x_start = self._manual_zone_selection_start
        x_end = event.xdata

        self._manual_zone_selection_rect = self.full_deform_ax.axvspan(
            x_start, x_end, alpha=0.3, color='#8b5cf6', zorder=0)
        self.full_deform_canvas.draw_idle()

    def _on_manual_zone_release(self, event):
        """Обработчик отпускания мыши - создаёт новый участок."""
        if not self._manual_zone_selection_active:
            return

        # Отключаем обработчик движения мыши
        if self._manual_zone_motion_id is not None:
            self.full_deform_canvas.mpl_disconnect(self._manual_zone_motion_id)
            self._manual_zone_motion_id = None

        if event.inaxes != self.full_deform_ax or self._manual_zone_selection_start is None:
            # Удаляем выделение если отпустили вне графика
            if self._manual_zone_selection_rect is not None:
                self._manual_zone_selection_rect.remove()
                self._manual_zone_selection_rect = None
                self.full_deform_canvas.draw()
            return

        x_start = self._manual_zone_selection_start
        x_end = event.xdata

        # Меняем местами, если выбрано справа налево
        if x_start > x_end:
            x_start, x_end = x_end, x_start

        # Проверяем минимальную ширину диапазона
        if abs(x_end - x_start) < 0.1:
            self.status_var.set("Участок слишком мал, попробуйте снова")
            # Удаляем выделение
            if self._manual_zone_selection_rect is not None:
                self._manual_zone_selection_rect.remove()
                self._manual_zone_selection_rect = None
                self.full_deform_canvas.draw()
            return

        # Удаляем прямоугольник выделения
        if self._manual_zone_selection_rect is not None:
            self._manual_zone_selection_rect.remove()
            self._manual_zone_selection_rect = None
            self.full_deform_canvas.draw()

        # Отключаем обработчики
        self._disconnect_manual_zone_handlers()
        self._manual_zone_selection_active = False

        # Добавляем новый участок
        self._add_manual_zone(x_start, x_end)

    def _add_manual_zone(self, x_start, x_end):
        """Добавляет вручную выбранный участок в список."""
        # Получаем текущую скорость
        try:
            speed_kmh = float(self.deform_speed_var.get())
        except:
            speed_kmh = SPEED_KMH_DEFAULT

        # Вычисляем путь из времени
        time_ms = self.deformation_analyzer.time
        try:
            speed_ms = speed_kmh / 3.6
        except (ValueError, TypeError):
            speed_ms = SPEED_KMH_DEFAULT / 3.6
        
        # Переводим время в расстояние (метры)
        x = (time_ms - time_ms[0]) / 1000.0 * speed_ms

        # Извлекаем деформации в выбранном диапазоне
        mask = (x >= x_start) & (x <= x_end)
        x_filtered_global = x[mask]  # Координаты в общей системе
        
        # Создаём локальные координаты от 0
        x_filtered = x_filtered_global - x_filtered_global[0]
        
        # Получаем центрированные деформации
        data = self.deformation_analyzer.data
        if self.deformation_analyzer.global_baseline is None:
            self.deformation_analyzer.prepare()
        base = self.deformation_analyzer.global_baseline
        defs_centered = data - base
        defs = defs_centered[mask, :]

        if len(x_filtered) == 0:
            messagebox.showwarning("Внимание", "В выбранном диапазоне нет данных")
            return

        # Находим индексы начала и конца в исходных данных
        start_idx = np.where(mask)[0][0]
        end_idx = np.where(mask)[0][-1]
        
        # Получаем время для участка
        time_filtered = time_ms[mask]
        
        # Находим пиковые значения
        peak_vals = np.min(defs, axis=0)  # Минимум по каждому слою (пик деформации)
        peak_indices = np.argmin(defs, axis=0)
        
        # Находим слой с наибольшей деформацией
        largest_layer = np.argmin(peak_vals)
        largest_value = peak_vals[largest_layer]
        largest_idx = peak_indices[largest_layer]
        largest_x = x_filtered[largest_idx]  # Используем локальные координаты
        largest_time = time_filtered[largest_idx]
        
        # Пиковая координата X (по самому большому пику)
        peak_x = largest_x
        peak_time = largest_time
        
        # Вертикальные значения в точке максимального пика
        vert_values = defs[largest_idx, :]
        
        # Разницы между соседними слоями в точке пика
        delta_y_at_largest = np.diff(vert_values)
        
        # Пытаемся определить два пика для расчёта скорости
        # Используем ТУ ЖЕ логику, что и в DeformationAnalyzer.zone_result()
        first_two_peak_times = []
        
        # Используем самый нижний слой (последний)
        bottom_layer_defs = defs[:, -1]
        
        # Алгоритм поиска двух последовательных под-участков с крупными амплитудами:
        # 1. Найти старт и окончание крупной амплитуды (порог 30% от максимума)
        # 2. Внутри каждого под-участка найти наибольшее значение отклонения
        # 3. Если несколько максимумов подряд, взять последнее по времени
        # 4. Найти два таких под-участка, использовать их пики для расчёта
        
        max_val = np.max(np.abs(bottom_layer_defs))
        threshold = max_val * 0.3  # порог 30% от максимума
        
        # Находим все точки где сигнал превышает порог по абсолютной величине
        above_threshold = np.where(np.abs(bottom_layer_defs) > threshold)[0]
        
        if len(above_threshold) > 0:
            # Группируем соседние точки в под-участки (разрыв > 50 мс = новый участок)
            # Вычисляем gap_points из dt_ms анализатора
            dt_ms = self.deformation_analyzer.dt_ms
            gap_points = max(1, int(round(50.0 / dt_ms)))
            
            sub_zones = []
            start = above_threshold[0]
            prev = above_threshold[0]
            
            for idx in above_threshold[1:]:
                if idx - prev > gap_points:
                    # Новый под-участок
                    sub_zones.append((start, prev))
                    start = idx
                prev = idx
            sub_zones.append((start, prev))
            
            # Для каждого под-участка находим пик (максимум по абсолютной величине, при нескольких - последний по времени)
            sub_zone_peaks = []
            for s, e in sub_zones:
                # Находим максимальное значение по абсолютной величине в под-участке
                abs_vals = np.abs(bottom_layer_defs[s:e+1])
                max_val_zone = np.max(abs_vals)
                # Находим все индексы где значение равно максимуму
                max_indices = np.where(abs_vals == max_val_zone)[0]
                # Берём последний по времени (последний индекс)
                peak_local_idx = max_indices[-1]
                peak_global_idx = s + peak_local_idx
                sub_zone_peaks.append(peak_global_idx)
            
            # Если нашли хотя бы 2 под-участка, берём первые два
            if len(sub_zone_peaks) >= 2:
                first_peak_idx = sub_zone_peaks[0]
                second_peak_idx = sub_zone_peaks[1]
                first_two_peak_times = [time_filtered[first_peak_idx], time_filtered[second_peak_idx]]
            elif len(sub_zone_peaks) == 1:
                # Только один под-участок - ищем второй пик как локальный максимум внутри него
                s, e = sub_zones[0]
                abs_vals = np.abs(bottom_layer_defs[s:e+1])
                peak_indices = []
                for i in range(1, len(abs_vals) - 1):
                    if abs_vals[i] > abs_vals[i-1] and abs_vals[i] > abs_vals[i+1]:
                        if abs_vals[i] > threshold * 0.5:
                            peak_indices.append(s + i)
                
                if len(peak_indices) >= 2:
                    first_peak_idx = peak_indices[0]
                    second_peak_idx = peak_indices[-1]
                    first_two_peak_times = [time_filtered[first_peak_idx], time_filtered[second_peak_idx]]
                else:
                    first_two_peak_times = [time_filtered[sub_zone_peaks[0]], None]
        
        # Если не удалось, берём скорость из первого автоматического участка
        if not first_two_peak_times or first_two_peak_times[0] is None:
            for zone_data in self._deformation_zones:
                # Проверяем является ли это автоматическим участком (индекс, а не словарь)
                if isinstance(zone_data, int):
                    # Автоматический участок - получаем его результаты
                    zone_result = self.deformation_analyzer.zone_result(zone_data, speed_kmh)
                    zone_times = zone_result.get('first_two_peak_times', [])
                    if zone_times and len(zone_times) >= 2 and zone_times[0] is not None and zone_times[1] is not None:
                        # Используем такое же соотношение времён для ручного участка
                        dt_known = zone_times[1] - zone_times[0]
                        duration_manual = time_filtered[-1] - time_filtered[0]
                        # Масштабируем интервал пропорционально длине участка
                        scale = duration_manual / zone_result['duration_ms'] if zone_result['duration_ms'] > 0 else 1.0
                        dt_scaled = dt_known * scale
                        # Размещаем два пика симметрично внутри участка
                        t_center = (time_filtered[0] + time_filtered[-1]) / 2.0
                        first_two_peak_times = [t_center - dt_scaled / 2.0, t_center + dt_scaled / 2.0]
                        break
        
        # Создаём результат для нового участка с полным набором полей
        result = {
            'zone_idx': len(self._deformation_zones),
            'start_idx': start_idx,
            'end_idx': end_idx,
            't_start': time_filtered[0],
            't_end': time_filtered[-1],
            'duration_ms': time_filtered[-1] - time_filtered[0],
            'x': x_filtered,  # Локальные координаты от 0
            'time': time_filtered,
            'defs': defs,
            'x_start': 0.0,  # Начало всегда 0
            'x_end': x_filtered[-1],  # Конец в локальных координатах
            'base': base,  # Базовый уровень (одномерный массив)
            'peak_x': peak_x,
            'peak_time': peak_time,
            'peak_vals': peak_vals,
            'first_two_peak_times': first_two_peak_times,  # Вычисленные или взятые из известного участка
            'largest_layer': largest_layer,
            'largest_x': largest_x,
            'largest_time': largest_time,
            'largest_value': largest_value,
            'vert_values': vert_values,
            'delta_y_at_largest': delta_y_at_largest,
            'manual': True  # Флаг что участок добавлен вручную
        }

        # Добавляем участок в список зон
        self._deformation_zones.append(result)
        zone_idx = len(self._deformation_zones) - 1

        # Создаём вкладку для нового участка
        self._build_deformation_tabs(speed_kmh)

        self.status_var.set(f"Добавлен участок {zone_idx + 1}: {x_start:.3f} — {x_end:.3f} м")

    def _disconnect_manual_zone_handlers(self):
        """Отключение обработчиков выбора участка вручную."""
        if self._manual_zone_press_id is not None:
            try:
                self.full_deform_canvas.mpl_disconnect(self._manual_zone_press_id)
            except:
                pass
            self._manual_zone_press_id = None

        if self._manual_zone_release_id is not None:
            try:
                self.full_deform_canvas.mpl_disconnect(self._manual_zone_release_id)
            except:
                pass
            self._manual_zone_release_id = None

        if self._manual_zone_motion_id is not None:
            try:
                self.full_deform_canvas.mpl_disconnect(self._manual_zone_motion_id)
            except:
                pass
            self._manual_zone_motion_id = None

        self._manual_zone_selection_active = False

    # === Peak selection methods ===

    def _apply_manual_zero(self):
        pass  # Removed - no longer used

    def _reset_manual_zero(self):
        pass  # Removed - no longer used

    def _reset_peak_selection(self):
        """Сброс выбранного диапазона и возврат к автоматическому определению."""
        if self._peak_selection_rect is not None:
            self._peak_selection_rect.remove()
            self._peak_selection_rect = None
        self._disconnect_peak_handlers()
        self._peak_selection_active = False
        self._peak_range = None
        # Пересчитываем пики с использованием автоматических диапазонов
        self._update_auto_peak_ranges()
        self.status_var.set("Диапазон сброшен")

    def _disconnect_peak_handlers(self):
        """Отключение обработчиков событий выделения диапазона."""
        if self._peak_press_id is not None:
            self.result_canvas.mpl_disconnect(self._peak_press_id)
            self._peak_press_id = None
        if self._peak_release_id is not None:
            self.result_canvas.mpl_disconnect(self._peak_release_id)
            self._peak_release_id = None

    def _update_auto_peak_ranges(self):
        """Автоматическое определение диапазонов между нулями и обновление вкладок (отключено)."""
        pass  # Отключено вместе с панелью пиковых значений

    def _update_peak_range_tabs(self, ranges):
        """Обновление вкладок для каждого диапазона (отключено)."""
        pass  # Отключено вместе с панелью пиковых значений

    def _on_peak_range_tab_changed(self, event):
        """Обработчик переключения вкладок диапазонов (отключено)."""
        pass  # Отключено вместе с панелью пиковых значений

    def _start_peak_selection(self):
        if not self.loader.result_channels:
            messagebox.showinfo("Информация", "Сначала загрузите данные и выполните расчёт")
            return
        self._disconnect_peak_handlers()
        self._peak_selection_active = True
        self._peak_selection_start = None
        if self._peak_selection_rect is not None:
            self._peak_selection_rect.remove()
            self._peak_selection_rect = None
            self.result_canvas.draw()
        self._peak_press_id = self.result_canvas.mpl_connect(
            'button_press_event', self._on_peak_press)
        self._peak_release_id = self.result_canvas.mpl_connect(
            'button_release_event', self._on_peak_release)
        self.status_var.set("Выберите диапазон на графике (кликните и перетащите)")

    def _on_peak_press(self, event):
        if not self._peak_selection_active:
            return
        if event.inaxes != self.result_ax:
            return
        self._peak_selection_start = event.xdata
        if self._peak_selection_rect is not None:
            self._peak_selection_rect.remove()
            self._peak_selection_rect = None
            self.result_canvas.draw()

    def _on_peak_release(self, event):
        if not self._peak_selection_active:
            return
        if event.inaxes != self.result_ax or self._peak_selection_start is None:
            return
        x_start = self._peak_selection_start
        x_end = event.xdata
        if x_start > x_end:
            x_start, x_end = x_end, x_start
        if abs(x_end - x_start) < 1:
            return

        self._peak_selection_rect = self.result_ax.axvspan(
            x_start, x_end, alpha=0.25, color='#fbbf24', zorder=0)
        self.result_canvas.draw()

        self.result_canvas.mpl_disconnect(self._peak_press_id)
        self.result_canvas.mpl_disconnect(self._peak_release_id)
        self._peak_selection_active = False

        self._calculate_and_draw_peaks(x_start, x_end)
        self._peak_range = (x_start, x_end)
        self.status_var.set(f"Диапазон: {x_start:.1f} — {x_end:.1f} мс")

    def _calculate_and_draw_peaks(self, x_start, x_end):
        if not self.loader.result_channels or self.loader.dynamics_time is None:
            return
        baselines = self.loader.channel_baselines or self.loader.channel_mins
        if self.loader.zero_point is None or baselines is None:
            return

        time = self.loader.dynamics_time
        mask = (time >= x_start) & (time <= x_end)
        zero_point = self.loader.zero_point
        DEVIATION_THRESHOLD = 0.0001  # mm

        names = []
        deviations = []
        peak_values = []
        for ch_name, ch_data in self.loader.result_channels.items():
            if ch_name not in baselines:
                continue
            ch_in_range = ch_data[mask]
            if len(ch_in_range) == 0:
                continue
            baseline = baselines[ch_name]
            # Для центрированных данных deviation считается от нуля (т.к. данные уже центрированы)
            max_in_range = float(np.max(ch_in_range))
            deviation = max_in_range  # Данные уже центрированы относительно своего baseline
            if deviation < DEVIATION_THRESHOLD:
                continue
            names.append(ch_name)
            deviations.append(deviation)
            peak_values.append(max_in_range)

        zero_mode = "вручную" if self.loader.manual_zero_point is not None else "авто"
        auto_zero = self.loader.auto_zero_point
        auto_text = f" (авто: {auto_zero:.3f})" if auto_zero is not None and zero_mode == "вручную" else ""

        if not names:
            self.peak_ax.clear()
            self.peak_ax.set_title("Профиль пиков")
            self.peak_ax.text(0.5, 0.5, "Значимых отклонений\nне обнаружено",
                              ha="center", va="center", transform=self.peak_ax.transAxes,
                              fontsize=11, color="#94a3b8", style="italic")
            self.peak_ax.set_axis_off()
            self.peak_info_label.configure(
                text=f"Ноль ({zero_mode}): {zero_point:.3f} мм{auto_text} | Порог: {DEVIATION_THRESHOLD} мм")
            self.peak_fig.tight_layout()
            self.peak_canvas.draw()
            return

        deltas = [abs(peak_values[i] - peak_values[i - 1]) for i in range(1, len(peak_values))]

        # Draw peak chart
        self.peak_ax.clear()
        self.peak_ax.set_title("Профиль пиков — Прогиб")

        n = len(names)
        max_dev = max(deviations)

        y_zero = 0.0
        self.peak_ax.axhline(y=y_zero, color='#94a3b8', linestyle='-', alpha=0.4, linewidth=2, zorder=1)
        self.peak_ax.text(0, y_zero + 0.15, f"Ноль: {zero_point:.3f} мм ({zero_mode})",
                          fontsize=8, color='#64748b', ha='center', va='bottom')

        for i, (name, dev, peak_val) in enumerate(zip(names, deviations, peak_values)):
            y_point = -(i + 1) * 0.8
            t = np.linspace(0, 1, 100)
            y_curve = y_point + (y_zero - y_point) * t
            x_right = dev * np.sqrt(t)
            x_left = -dev * np.sqrt(t)

            self.peak_ax.fill_betweenx(y_curve, x_left, x_right,
                                        alpha=0.10, color='#2563eb', zorder=2)
            self.peak_ax.plot(x_right, y_curve, color='#2563eb', linewidth=2.5, alpha=0.9, zorder=3)
            self.peak_ax.plot(x_left, y_curve, color='#2563eb', linewidth=2.5, alpha=0.9, zorder=3)
            self.peak_ax.plot(0, y_point, 'o', color='#dc2626', markersize=10,
                              markeredgecolor='white', markeredgewidth=2, zorder=5)

            delta_text = ""
            if i > 0:
                delta_text = f"  Δ={deltas[i - 1]:.3f} мм"
            self.peak_ax.annotate(
                f"  {name}: {dev:.3f} мм (пик {peak_val:.3f}){delta_text}",
                xy=(0, y_point), xytext=(max_dev * 0.15, y_point),
                fontsize=8, va='center', color='#1e293b',
                bbox=dict(boxstyle='round,pad=0.2',
                          facecolor='#fef3c7', edgecolor='#f59e0b',
                          alpha=0.9), zorder=4)

            if i > 0:
                y_prev = -(i) * 0.8
                y_mid = (y_point + y_prev) / 2
                self.peak_ax.annotate(
                    '', xy=(max_dev * 0.55, y_prev), xytext=(max_dev * 0.55, y_point),
                    arrowprops=dict(arrowstyle='<->', color='#059669', lw=1.5),
                    zorder=4)
                self.peak_ax.text(max_dev * 0.62, y_mid,
                                  f"Δ {deltas[i - 1]:.3f} мм",
                                  fontsize=7, color='#059669', va='center', fontweight='bold')

        self.peak_ax.set_xlim(-max_dev * 1.3, max_dev * 1.8)
        self.peak_ax.set_xlabel("Отклонение от нуля, мм")
        self.peak_ax.grid(True, axis='x', alpha=0.2)

        delta_parts = [f"{d:.3f} мм" for d in deltas]
        delta_str = " | Δ: " + ", ".join(delta_parts) if delta_parts else ""
        info = (f"Ноль ({zero_mode}): {zero_point:.3f} мм{auto_text} | "
                f"Порог: {DEVIATION_THRESHOLD} мм | Каналов: {n}{delta_str}")
        self.peak_info_label.configure(text=info)

        self.peak_fig.tight_layout()
        self.peak_canvas.draw()

    def _clear_peak_chart(self):
        if not hasattr(self, 'peak_ax') or self.peak_ax is None:
            return
        self.peak_ax.clear()
        self.peak_ax.set_title("Профиль пиков")
        self.peak_ax.text(0.5, 0.5, "Выберите диапазон\nна графике",
                          ha="center", va="center", transform=self.peak_ax.transAxes,
                          fontsize=11, color="#94a3b8", style="italic")
        self.peak_ax.set_axis_off()
        self.peak_info_label.configure(text="")
        self._peak_range = None
        if self._peak_selection_rect is not None:
            self._peak_selection_rect.remove()
            self._peak_selection_rect = None
            self.result_canvas.draw()
        self.peak_fig.tight_layout()
        self.peak_canvas.draw()

    def _draw_raw_chart(self):
        self.raw_ax.clear()
        self.raw_ax.set_title("Динамика")

        if self.loader.dynamics_channels:
            visible_any = False
            for i, (ch_name, ch_data) in enumerate(self.loader.dynamics_channels.items()):
                visible = True
                if hasattr(self, '_channel_vars') and ch_name in self._channel_vars:
                    visible = self._channel_vars[ch_name].get()
                if visible:
                    color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
                    self.raw_ax.plot(self.loader.dynamics_time, ch_data,
                                     linewidth=0.6, color=color, label=ch_name, rasterized=True)
                    visible_any = True
            if visible_any:
                self.raw_ax.legend(loc="upper right", fontsize=8)
            self.raw_ax.set_xlabel("Время, мсек")
            self.raw_ax.set_ylabel("Датчик Холла")
        elif self.loader.source_data is not None and not self.loader.source_data.empty:
            src_cols = list(self.loader.source_data.columns)
            src_time = src_cols[0]
            src_val = src_cols[1] if len(src_cols) > 1 else src_cols[0]
            self.raw_ax.plot(self.loader.source_data[src_time],
                             self.loader.source_data[src_val],
                             linewidth=0.6, color="#4CAF50", rasterized=True)
            self.raw_ax.set_xlabel(src_time)
            self.raw_ax.set_ylabel(src_val)
        else:
            self.raw_ax.text(0.5, 0.5, "Нет данных",
                             ha="center", va="center", transform=self.raw_ax.transAxes,
                             fontsize=12, color="#94a3b8")

        self.raw_ax.grid(True, alpha=0.2)
        self.raw_fig.tight_layout()
        self.raw_canvas.draw()

        self._draw_disp_chart()

    def _plot_calib_rising_curve(self, ax, disp, tug, color, label):
        """Рисует тарировку: восходящий участок ярко, скат — бледно."""
        disp = np.asarray(disp, dtype=float)
        tug = np.asarray(tug, dtype=float)
        
        # Фильтруем NaN и Inf
        valid_mask = np.isfinite(disp) & np.isfinite(tug)
        if not np.any(valid_mask):
            return  # Нет валидных данных
        
        disp = disp[valid_mask]
        tug = tug[valid_mask]
        
        if len(disp) < 2:
            return  # Недостаточно точек для графика
        
        min_idx, peak_idx = self.calculator._find_rising_indices(tug)

        if min_idx > 0:
            ax.plot(disp[:min_idx + 1], tug[:min_idx + 1],
                    color=color, linewidth=0.6, alpha=0.25)
        if peak_idx < len(disp) - 1:
            ax.plot(disp[peak_idx:], tug[peak_idx:],
                    color=color, linewidth=0.6, alpha=0.25, linestyle='--')
        ax.plot(disp[min_idx:peak_idx + 1], tug[min_idx:peak_idx + 1],
                color=color, linewidth=1.4, label=label)
        ax.plot(disp[min_idx], tug[min_idx], 'v', color=color, markersize=5, alpha=0.85)
        ax.plot(disp[peak_idx], tug[peak_idx], '^', color=color, markersize=5, alpha=0.85)

    def _draw_disp_chart(self, draw_magnet=True):
        self.disp_ax.clear()
        self.disp_ax.set_title("Тарировка")

        if self.loader.per_layer_calib:
            visible_any = False
            # Сортируем слои по порядку
            sorted_layers = _sort_layer_names(list(self.loader.per_layer_calib.keys()))
            
            # Счётчик цветов для датчиков (не слоёв)
            sensor_color_idx = 0
            
            for ch_name in sorted_layers:
                cal = self.loader.per_layer_calib[ch_name]
                visible = True
                if hasattr(self, '_channel_vars') and ch_name in self._channel_vars:
                    visible = self._channel_vars[ch_name].get()
                if visible:
                    # Каждый датчик получает свой цвет
                    for tug_name, tug_vals in cal["tug"].items():
                        sensor_color = CHANNEL_COLORS[sensor_color_idx % len(CHANNEL_COLORS)]
                        label = f"{ch_name} — {tug_name}"
                        self._plot_calib_rising_curve(
                            self.disp_ax, cal["disp"], tug_vals, sensor_color, label)
                        sensor_color_idx += 1
                    info = self.loader._per_layer_calib_info.get(ch_name)
                    if info:
                        r_left = info.get("range_left")
                        r_right = info.get("range_right")
                        if r_left is not None and isinstance(r_left, (int, float)):
                            self.disp_ax.axvline(r_left, color="#ef4444",
                                                 linewidth=1.0, linestyle="--", alpha=0.6)
                        if r_right is not None and isinstance(r_right, (int, float)):
                            self.disp_ax.axvline(r_right, color="#ef4444",
                                                 linewidth=1.0, linestyle="--", alpha=0.6)
                        visible_any = True
            if visible_any:
                self.disp_ax.legend(loc="upper right", fontsize=7)
            self.disp_ax.set_xlabel("мм")
            self.disp_ax.set_ylabel("Датчик Холла")
        elif self.loader.calib_channels and self.loader.calib_disp is not None:
            visible_any = False
            for i, (ch_name, ch_data) in enumerate(self.loader.calib_channels.items()):
                visible = True
                if hasattr(self, '_channel_vars') and ch_name in self._channel_vars:
                    visible = self._channel_vars[ch_name].get()
                if visible:
                    color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
                    self._plot_calib_rising_curve(
                        self.disp_ax, self.loader.calib_disp, ch_data, color, ch_name)
                    visible_any = True
            info = self.loader._global_calib_info
            if info:
                r_left = info.get("range_left")
                r_right = info.get("range_right")
                if r_left is not None and isinstance(r_left, (int, float)):
                    self.disp_ax.axvline(r_left, color="#ef4444",
                                         linewidth=1.0, linestyle="--", alpha=0.6)
                if r_right is not None and isinstance(r_right, (int, float)):
                    self.disp_ax.axvline(r_right, color="#ef4444",
                                         linewidth=1.0, linestyle="--", alpha=0.6)
            elif self.loader._overlap_range:
                rl, rr = self.loader._overlap_range
                self.disp_ax.axvline(rl, color="#ef4444", linewidth=1.0, linestyle="--", alpha=0.6)
                self.disp_ax.axvline(rr, color="#ef4444", linewidth=1.0, linestyle="--", alpha=0.6)
            if visible_any:
                self.disp_ax.legend(loc="upper right", fontsize=8)
            self.disp_ax.set_xlabel("мм")
            self.disp_ax.set_ylabel("Датчик Холла")
        elif self.loader.calib_data is not None and not self.loader.calib_data.empty:
            cal_cols = list(self.loader.calib_data.columns)
            cal_disp = cal_cols[0]
            cal_val = cal_cols[1] if len(cal_cols) > 1 else cal_cols[0]
            self.disp_ax.plot(self.loader.calib_data[cal_disp],
                              self.loader.calib_data[cal_val],
                              linewidth=0.6, color="#4CAF50", rasterized=True)
            self.disp_ax.set_xlabel(cal_disp)
            self.disp_ax.set_ylabel(cal_val)
        else:
            self.disp_ax.text(0.5, 0.5, "Нет данных",
                              ha="center", va="center", transform=self.disp_ax.transAxes,
                              fontsize=12, color="#94a3b8")

        for rl, rr in self._calib_range_highlights.values():
            self.disp_ax.axvspan(rl, rr, alpha=0.1, color='#fbbf24', zorder=0)

        self.disp_ax.grid(True, alpha=0.2)
        self.disp_fig.tight_layout()
        self.disp_canvas.draw()

        if draw_magnet:
            self._draw_magnet_chart()

    def _draw_magnet_chart(self):
        self.magnet_ax.clear()
        self.magnet_ax.set_title("Положение магнита — тарировка")

        if self.loader.per_layer_calib:
            visible_any = False
            # Сортируем слои по порядку
            sorted_layers = _sort_layer_names(list(self.loader.per_layer_calib.keys()))
            all_cals = [self.loader.per_layer_calib[name] for name in sorted_layers]
            
            # Проверяем наличие данных перед конкатенацией
            all_disp_parts = [c["disp"] for c in all_cals if "disp" in c and len(c.get("disp", [])) > 0]
            all_tug_vals = []
            for c in all_cals:
                if "tug" in c:
                    for v in c["tug"].values():
                        if len(v) > 0:
                            all_tug_vals.append(v)
            
            if not all_disp_parts or not all_tug_vals:
                self.magnet_ax.text(0.5, 0.5, "Нет данных тарировки",
                                    ha="center", va="center", transform=self.magnet_ax.transAxes,
                                    fontsize=13, color="#94a3b8", style="italic")
                self.magnet_ax.set_axis_off()
                return
            
            all_disp = np.concatenate(all_disp_parts)
            all_tugs = np.concatenate(all_tug_vals)
            
            # Фильтруем NaN и Inf перед установкой лимитов
            all_disp_valid = all_disp[np.isfinite(all_disp)]
            all_tugs_valid = all_tugs[np.isfinite(all_tugs)]
            
            if len(all_disp_valid) == 0 or len(all_tugs_valid) == 0:
                self.magnet_ax.text(0.5, 0.5, "Нет валидных данных (все NaN)",
                                    ha="center", va="center", transform=self.magnet_ax.transAxes,
                                    fontsize=13, color="#94a3b8", style="italic")
                self.magnet_ax.set_axis_off()
                return
            
            self.magnet_ax.set_xlim(all_disp_valid.min(), all_disp_valid.max())
            y_margin = (all_tugs_valid.max() - all_tugs_valid.min()) * 0.05
            self.magnet_ax.set_ylim(all_tugs_valid.min() - y_margin, all_tugs_valid.max() + y_margin)

            for ch_name in sorted_layers:
                cal = self.loader.per_layer_calib[ch_name]
                visible = True
                if hasattr(self, '_channel_vars') and ch_name in self._channel_vars:
                    visible = self._channel_vars[ch_name].get()
                if not visible:
                    continue
                visible_any = True

                # Используем цвет слоя
                layer_color = _get_layer_color(ch_name, sorted_layers)
                
                layer_ix = self.loader._per_layer_intersections.get(ch_name, {})
                selected = self.loader._per_layer_selected_sensor.get(ch_name)
                magnet_x = self.loader._per_layer_magnet_x.get(ch_name)

                for tug_name, tug_vals in cal["tug"].items():
                    # Фильтруем NaN и Inf перед отрисовкой
                    disp_data = cal["disp"]
                    valid_mask = np.isfinite(disp_data) & np.isfinite(tug_vals)
                    if not np.any(valid_mask):
                        continue
                    
                    disp_clean = disp_data[valid_mask]
                    tug_clean = tug_vals[valid_mask]
                    
                    is_sel = (tug_name == selected)
                    lw = 2.2 if is_sel else 0.6
                    alpha = 1.0 if is_sel else 0.4
                    suffix = " *" if is_sel else ""
                    label = f"{ch_name} — {tug_name}{suffix}"
                    self.magnet_ax.plot(disp_clean, tug_clean,
                                        linewidth=lw, color=layer_color, alpha=alpha, label=label, rasterized=(not is_sel))

                    ix_info = layer_ix.get(tug_name, {})
                    mid_y = ix_info.get('mid_y')
                    if mid_y is None:
                        mid_idx = len(tug_vals) // 2
                        mid_y = tug_vals[mid_idx]
                    x_pts = ix_info.get('x_points', np.array([]))

                    self.magnet_ax.axhline(y=mid_y, color=layer_color, linewidth=0.8,
                                           linestyle='--', alpha=0.5)
                    if len(x_pts) > 0:
                        self.magnet_ax.plot(x_pts, np.full_like(x_pts, mid_y), 'o',
                                            color=layer_color, markersize=5,
                                            markeredgecolor='black', markeredgewidth=0.6, zorder=5)

                if magnet_x is not None:
                    y_vals = [np.interp(magnet_x, cal["disp"], tv) for tv in cal["tug"].values()]
                    y_mark = float(np.mean(y_vals)) if y_vals else 0
                    self.magnet_ax.axvline(x=magnet_x, color='red', linewidth=2.0,
                                           linestyle='-', alpha=0.8, zorder=6)
                    self.magnet_ax.plot(magnet_x, y_mark, 'v', color='red',
                                        markersize=9, zorder=7)
                    sel_txt = f", {selected}" if selected else ""
                    self.magnet_ax.annotate(
                        f"{ch_name}: X={magnet_x:.1f} мм{sel_txt}",
                        xy=(magnet_x, y_mark), xytext=(5, 10),
                        textcoords='offset points', fontsize=8,
                        color='red', fontweight='bold')
            if visible_any:
                self.magnet_ax.legend(loc="upper right", fontsize=7)
            self.magnet_ax.set_xlabel("мм")
            self.magnet_ax.set_ylabel("Датчик Холла")
        elif self.loader.calib_channels and self.loader.magnet_position is not None:
            disp = self.loader.calib_disp

            if disp is None or len(disp) == 0 or not self.loader.calib_channels:
                self.magnet_ax.text(0.5, 0.5, "Нет данных тарировки",
                                    ha="center", va="center", transform=self.magnet_ax.transAxes,
                                    fontsize=13, color="#94a3b8", style="italic")
                self.magnet_ax.set_axis_off()
                return

            x_min, x_max = disp.min(), disp.max()
            tug_vals = [v for v in self.loader.calib_channels.values() if len(v) > 0]
            if not tug_vals:
                self.magnet_ax.text(0.5, 0.5, "Нет данных датчиков Холла",
                                    ha="center", va="center", transform=self.magnet_ax.transAxes,
                                    fontsize=13, color="#94a3b8", style="italic")
                self.magnet_ax.set_axis_off()
                return
            all_tugs = np.concatenate(tug_vals)
            y_min, y_max = all_tugs.min(), all_tugs.max()
            y_margin = (y_max - y_min) * 0.05
            self.magnet_ax.set_xlim(x_min, x_max)
            self.magnet_ax.set_ylim(y_min - y_margin, y_max + y_margin)

            selected = getattr(self.loader, '_selected_calib_auto', None)

            for i, (ch_name, ch_data) in enumerate(self.loader.calib_channels.items()):
                visible = True
                if hasattr(self, '_channel_vars') and ch_name in self._channel_vars:
                    visible = self._channel_vars[ch_name].get()
                if not visible:
                    continue

                color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
                is_selected = (ch_name == selected)

                lw = 2.5 if is_selected else 0.6
                alpha = 1.0 if is_selected else 0.4
                label = f"{ch_name} *" if is_selected else ch_name
                self.magnet_ax.plot(disp, ch_data, linewidth=lw, color=color, alpha=alpha, label=label, rasterized=(not is_selected))

                if ch_name in self.loader._magnet_intersections:
                    info = self.loader._magnet_intersections[ch_name]
                    mid_y = info['mid_y']
                    x_pts = info['x_points']

                    self.magnet_ax.axhline(y=mid_y, color=color, linewidth=0.8, linestyle='--', alpha=0.5)

                    self.magnet_ax.plot(x_pts, np.full_like(x_pts, mid_y), 'o',
                                        color=color, markersize=6, markeredgecolor='black',
                                        markeredgewidth=0.8, zorder=5)

            mag_x = self.loader._magnet_x
            if mag_x is not None:
                self.magnet_ax.axvline(x=mag_x, color='red', linewidth=2.0, linestyle='-',
                                       label=f"Магнит X={mag_x:.1f}")

                y_lo, y_hi = self.magnet_ax.get_ylim()
                y_mark = y_lo + (y_hi - y_lo) * 0.03
                self.magnet_ax.plot(mag_x, y_mark, 'v', color='red', markersize=9, zorder=6)

            self.magnet_ax.legend(loc="upper right", fontsize=7)
            self.magnet_ax.set_xlabel("мм")
            self.magnet_ax.set_ylabel("Датчик Холла")
        else:
            self.magnet_ax.text(0.5, 0.5, "Нет данных",
                                ha="center", va="center", transform=self.magnet_ax.transAxes,
                                fontsize=12, color="#94a3b8")

        self.magnet_ax.grid(True, alpha=0.2)
        self.magnet_fig.tight_layout()
        self.magnet_canvas.draw()

    def _on_raw_tab_changed(self, event):
        tab_idx = self.raw_notebook.index(self.raw_notebook.select())
        self.raw_toolbar.pack_forget()
        self.disp_toolbar.pack_forget()
        self.magnet_toolbar.pack_forget()
        if tab_idx == 0:
            self.raw_toolbar.pack(fill=tk.X, expand=True)
            self.raw_toolbar.update()
        elif tab_idx == 1:
            self.disp_toolbar.pack(fill=tk.X, expand=True)
            self.disp_toolbar.update()
        else:
            self.magnet_toolbar.pack(fill=tk.X, expand=True)
            self.magnet_toolbar.update()

    def _on_source_tab_changed(self, event):
        try:
            tab_idx = self.source_notebook.index(self.source_notebook.select())
            self._selected_source_layer = list(self._source_tabs.keys())[tab_idx]
        except (tk.TclError, IndexError):
            self._selected_source_layer = None
        self._update_calib_notebook_for_layer()
        self._draw_disp_chart()
        self._draw_magnet_chart()
        # Обновляем автоматические диапазоны для пиков при переключении слоя
        self._update_auto_peak_ranges()

    def _update_calib_notebook_for_layer(self):
        for t in self._calib_tabs.values():
            self.calib_notebook.forget(t)
        self._calib_tabs.clear()

        layer = self._selected_source_layer
        if not layer or layer not in self.loader.per_layer_calib:
            frame = ttk.Frame(self.calib_notebook)
            self._calib_tabs["Нет данных"] = frame
            self.calib_notebook.add(frame, text="  Нет данных  ")
            lbl = ttk.Label(frame, text="Тарировка не загружена для этого слоя",
                            background=PANEL_BG, foreground="#94a3b8",
                            font=("Segoe UI", 11, "italic"))
            lbl.pack(expand=True)
            return

        cal = self.loader.per_layer_calib[layer]
        frame = ttk.Frame(self.calib_notebook)
        self._calib_tabs[layer] = frame
        self.calib_notebook.add(frame, text=f"  {layer}  ")
        tree = self._make_tree(frame)
        data = {"Перемещение, мм": cal["disp"]}
        for tug_name, tug_vals in cal["tug"].items():
            data[tug_name] = tug_vals
        df = pd.DataFrame(data)
        self._populate_tree(tree, df)

    def load_temperature(self):
        path = filedialog.askopenfilename(
            title="Выберите файл Температуры (CSV/XLSX)",
            filetypes=[("Все файлы", "*.csv *.xlsx"), ("CSV файлы", "*.csv"), ("Excel файлы", "*.xlsx")]
        )
        if not path:
            return
        try:
            self.status_var.set("Загрузка температур...")
            
            # Мгновенная загрузка без блокировки UI
            # Не создаём новый DataLoader, используем существующий
            if path.lower().endswith('.xlsx'):
                self.loader.load_temperature_xlsx(path)
            else:
                self.loader.load_temperature_csv(path)
            self._temp_file_path = Path(path)
            
            # Обновляем UI через after() чтобы не блокировать интерфейс
            self.root.after(0, self._finalize_temperature_load)
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")
    
    def _finalize_temperature_load(self):
        """Финализация загрузки температур в главном потоке."""
        try:
            self.global_notebook.select(self.tab_temp)

            self._populate_tree(self.temp_tree, self._make_temp_df())
            self._update_temp_channel_toggles()
            self._draw_temp_chart()
            self._update_temp_stats()

            self.file_label.configure(text=f"Температуры: {self._temp_file_path.name}")
            n_ch = len(self.loader.temp_channels) if self.loader.temp_channels else 0
            self.status_var.set(f"Загружены температуры: {self._temp_file_path.name} ({n_ch} каналов)")
            self.stats_var.set(f"Температуры: {n_ch} каналов  |  {len(self.loader.temp_time)} точек")
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))
            self.status_var.set("Ошибка загрузки")

    def _make_temp_df(self):
        if self.loader.temp_data is None or self.loader.temp_channels is None:
            return pd.DataFrame()
        cols = {"Дата": self.loader.temp_time}
        for ch_name, ch_vals in self.loader.temp_channels.items():
            cols[ch_name] = ch_vals
        return pd.DataFrame(cols)

    def _update_temp_channel_toggles(self):
        for w in self.temp_toggle_frame.winfo_children():
            w.destroy()
        if not self.loader.temp_channels:
            return

        ttk.Label(self.temp_toggle_frame, text="Слои:", background=BG,
                  font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(4, 4))

        self._temp_channel_vars = {}
        for i, ch_name in enumerate(self.loader.temp_channels.keys()):
            var = tk.BooleanVar(value=True)
            self._temp_channel_vars[ch_name] = var
            color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
            cb = tk.Checkbutton(self.temp_toggle_frame, text=ch_name, variable=var,
                                bg=BG, fg=color, selectcolor=BG,
                                activebackground=BG, activeforeground=color,
                                font=("Segoe UI", 9, "bold"),
                                command=self._draw_temp_chart)
            cb.pack(side=tk.LEFT, padx=2)

    def _draw_temp_chart(self):
        self.temp_ax.clear()
        self.temp_ax.set_title("Температура")

        if self.loader.temp_channels:
            visible_any = False
            for i, (ch_name, ch_data) in enumerate(self.loader.temp_channels.items()):
                visible = True
                if hasattr(self, '_temp_channel_vars') and ch_name in self._temp_channel_vars:
                    visible = self._temp_channel_vars[ch_name].get()
                if visible:
                    color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
                    self.temp_ax.plot(self.loader.temp_time, ch_data,
                                      linewidth=0.8, color=color, label=ch_name)
                    visible_any = True
            if visible_any:
                self.temp_ax.legend(loc="upper right", fontsize=8)
            self.temp_ax.set_xlabel("Дата")
            self.temp_ax.set_ylabel("Температура, °C")
        else:
            self.temp_ax.text(0.5, 0.5, "Нет данных",
                              ha="center", va="center", transform=self.temp_ax.transAxes,
                              fontsize=12, color="#94a3b8")

        self.temp_ax.grid(True, alpha=0.3)
        self.temp_fig.autofmt_xdate()
        self.temp_fig.tight_layout()
        self.temp_canvas.draw()

    def _update_temp_stats(self):
        self.temp_stats_text.delete("1.0", tk.END)
        if self.loader.temp_channels is None or not self.loader.temp_channels:
            self.temp_stats_text.insert(tk.END, "Нет данных")
            return
        lines = []
        lines.append(f"Файл: {self._temp_file_path.name if self._temp_file_path else '—'}")
        lines.append(f"Точек: {len(self.loader.temp_time)}")
        lines.append(f"Слоев: {len(self.loader.temp_channels)}")
        lines.append("")
        for ch_name, ch_data in self.loader.temp_channels.items():
            mn = np.min(ch_data)
            mx = np.max(ch_data)
            avg = np.mean(ch_data)
            lines.append(f"{ch_name}:  min={mn:.1f}  max={mx:.1f}  avg={avg:.1f} °C")
        self.temp_stats_text.insert(tk.END, "\n".join(lines))

    def save_file(self):
        logger.info("=== Начало сохранения файла ===")
        if self.loader.result_df is None or self.loader.result_df.empty:
            messagebox.showwarning("Внимание", "Нет данных для сохранения. Сначала выполните расчёт.")
            return

        ts = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
        if self._file_path:
            stem = self._file_path.stem
        else:
            stem = "Результат"
        default_name = f"{stem}_результат_{ts}.xlsx"

        path = filedialog.asksaveasfilename(
            title="Сохранить результат",
            defaultextension=".xlsx",
            filetypes=[("Excel файлы", "*.xlsx")],
            initialfile=default_name
        )
        if not path:
            return

        try:
            self.status_var.set("Сохранение...")
            self.root.update_idletasks()

            wb_out = openpyxl.Workbook()
            
            # ===========================================
            # ЛИСТ 1: Динамика
            # ===========================================
            ws_dyn = wb_out.active
            ws_dyn.title = "Динамика"
            
            logger.info(f"Лист 'Динамика': dynamics_channels={self.loader.dynamics_channels.keys() if self.loader.dynamics_channels else None}")
            logger.info(f"Лист 'Динамика': dynamics_time length={len(self.loader.dynamics_time) if self.loader.dynamics_time is not None and len(self.loader.dynamics_time) > 0 else 0}")
            
            # Заголовки
            ws_dyn.cell(row=1, column=1, value="Время, мсек")
            if self.loader.dynamics_channels:
                # Сортируем каналы в правильном порядке
                sorted_dynamics_names = _sort_layer_names(list(self.loader.dynamics_channels.keys()))
                for col_idx, ch_name in enumerate(sorted_dynamics_names, start=2):
                    ws_dyn.cell(row=1, column=col_idx, value=ch_name)
            
            # Данные
            if self.loader.dynamics_time is not None and len(self.loader.dynamics_time) > 0:
                n_rows = len(self.loader.dynamics_time)
                for i in range(n_rows):
                    ws_dyn.cell(row=i + 2, column=1, value=self.loader.dynamics_time[i])
                    if self.loader.dynamics_channels:
                        for col_idx, ch_name in enumerate(sorted_dynamics_names, start=2):
                            ch_data = self.loader.dynamics_channels[ch_name]
                            if i < len(ch_data):
                                ws_dyn.cell(row=i + 2, column=col_idx, value=ch_data[i])
            
            # Автоширина колонок
            ws_dyn.column_dimensions["A"].width = 15
            for col_idx in range(2, len(self.loader.dynamics_channels) + 2 if self.loader.dynamics_channels else 2):
                col_letter = openpyxl.utils.get_column_letter(col_idx)
                ws_dyn.column_dimensions[col_letter].width = 14
            
            # ===========================================
            # ЛИСТ 2: Тарировка
            # Формат: слой1 | Датчик Холла 1 | Датчик Холла 2 | ...
            # ===========================================
            ws_calib = wb_out.create_sheet(title="Тарировка")
            
            # Собираем все имена датчиков из всех слоев
            all_sensors = set()
            if self.loader.per_layer_calib:
                for layer_data in self.loader.per_layer_calib.values():
                    tug_data = layer_data.get("tug", {})
                    if isinstance(tug_data, dict):
                        all_sensors.update(tug_data.keys())
            all_sensors = sorted(list(all_sensors))
            
            # Заголовки: Слой | Датчик 1 | Датчик 2 | ...
            ws_calib.cell(row=1, column=1, value="Слой")
            for col_idx, sensor_name in enumerate(all_sensors, start=2):
                ws_calib.cell(row=1, column=col_idx, value=sensor_name)
            
            # Данные тарировки по слоям
            row_idx = 2
            logger.info(f"Лист 'Тарировка': per_layer_calib exists={self.loader.per_layer_calib is not None}")
            if self.loader.per_layer_calib:
                logger.info(f"Лист 'Тарировка': количество слоев={len(self.loader.per_layer_calib)}")
                
                # Сортируем слои в правильном порядке (1, 2, 3... а не 1, 10, 2)
                sorted_layer_names = _sort_layer_names(list(self.loader.per_layer_calib.keys()))
                
                for layer_name in sorted_layer_names:
                    calib_data = self.loader.per_layer_calib[layer_name]
                    disp_vals = calib_data.get("disp", [])
                    tug_data = calib_data.get("tug", {})
                    
                    logger.info(f"  Слой '{layer_name}': calib_data keys={calib_data.keys() if isinstance(calib_data, dict) else type(calib_data)}")
                    logger.info(f"    disp_vals type={type(disp_vals)}, value={disp_vals if not hasattr(disp_vals, '__len__') or len(disp_vals) < 10 else f'array[{len(disp_vals)}]'}")
                    logger.info(f"    tug_data keys={tug_data.keys() if isinstance(tug_data, dict) else type(tug_data)}")
                    
                    # Проверка на numpy массив или список
                    if hasattr(disp_vals, '__len__') and not isinstance(disp_vals, (str, bytes)):
                        n_disp = len(disp_vals)
                    else:
                        n_disp = 0
                    
                    # Записываем данные для каждого значения перемещения
                    for i in range(n_disp):
                        ws_calib.cell(row=row_idx, column=1, value=f"{layer_name}")
                        
                        # Для каждого датчика записываем значение в свою колонку
                        for col_idx, sensor_name in enumerate(all_sensors, start=2):
                            sensor_data = tug_data.get(sensor_name, [])
                            if hasattr(sensor_data, '__len__') and not isinstance(sensor_data, (str, bytes)) and i < len(sensor_data):
                                ws_calib.cell(row=row_idx, column=col_idx, value=float(sensor_data[i]))
                            else:
                                ws_calib.cell(row=row_idx, column=col_idx, value="")
                        
                        # Дополнительно записываем перемещение в последнюю колонку после всех датчиков
                        ws_calib.cell(row=row_idx, column=len(all_sensors) + 2, value=float(disp_vals[i]))
                        row_idx += 1
            
            # Добавляем заголовок для колонки перемещения
            ws_calib.cell(row=1, column=len(all_sensors) + 2, value="Перемещение, мм")
            
            # Автоширина колонок
            ws_calib.column_dimensions["A"].width = 20
            for col_idx, sensor_name in enumerate(all_sensors, start=2):
                col_letter = openpyxl.utils.get_column_letter(col_idx)
                ws_calib.column_dimensions[col_letter].width = 18
            # Колонка с перемещением
            disp_col_letter = openpyxl.utils.get_column_letter(len(all_sensors) + 2)
            ws_calib.column_dimensions[disp_col_letter].width = 18
            
            # ===========================================
            # ЛИСТ 3: Результат расчета
            # ===========================================
            ws_result = wb_out.create_sheet(title="Результат расчета")
            
            ws_result.cell(row=1, column=1, value="Время, мсек")
            ws_result.cell(row=1, column=2, value="Перемещение, мм")
            
            # Записываем основные результаты
            res_col = 3
            logger.info(f"Лист 'Результат': result_df empty={self.loader.result_df.empty if self.loader.result_df is not None else True}")
            if self.loader.result_df is not None and not self.loader.result_df.empty:
                for i, (_, row) in enumerate(self.loader.result_df.iterrows()):
                    ws_result.cell(row=i + 2, column=1, value=row.get("Время, мсек", 0))
                    ws_result.cell(row=i + 2, column=2, value=row.get("Перемещение, мм", 0))
                
                # Если есть результаты по всем каналам (слоям)
                logger.info(f"Лист 'Результат': result_channels exists={self.loader.result_channels is not None}")
                if self.loader.result_channels:
                    logger.info(f"Лист 'Результат': количество каналов={len(self.loader.result_channels)}")
                    ws_result.cell(row=1, column=res_col, value="Перемещения по слоям")
                    
                    # Сортируем слои в правильном порядке (1, 2, 3... а не 1, 10, 2)
                    sorted_channel_names = _sort_layer_names(list(self.loader.result_channels.keys()))
                    
                    for ch_name in sorted_channel_names:
                        ch_data = self.loader.result_channels[ch_name]
                        logger.info(f"  Канал '{ch_name}': type={type(ch_data)}, length={len(ch_data) if hasattr(ch_data, '__len__') else 'N/A'}")
                        ws_result.cell(row=2, column=res_col, value=ch_name)
                        time_col = 1  # Время уже в колонке 1
                        for i, val in enumerate(ch_data):
                            if self.loader.dynamics_time is not None and len(self.loader.dynamics_time) > 0 and i < len(self.loader.dynamics_time):
                                ws_result.cell(row=i + 2, column=time_col, value=self.loader.dynamics_time[i])
                            ws_result.cell(row=i + 2, column=res_col, value=val)
                        res_col += 1
            
            ws_result.column_dimensions["A"].width = 15
            ws_result.column_dimensions["B"].width = 16
            for col_idx in range(3, res_col):
                col_letter = openpyxl.utils.get_column_letter(col_idx)
                ws_result.column_dimensions[col_letter].width = 14

            wb_out.save(path)
            wb_out.close()
            self.status_var.set(f"Сохранено: {Path(path).name}")
            logger.info("=== Успешное завершение сохранения ===")
        except Exception as e:
            logger.error(f"Ошибка сохранения: {e}", exc_info=True)
            messagebox.showerror("Ошибка сохранения", str(e))
            self.status_var.set("Ошибка сохранения")


def main():
    root = tk.Tk()
    app = DinamikaApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
