#!/usr/bin/env python3
"""
ASC文件合并工具
支持多个Vector ASC格式CAN报文文件的合并，自动处理时间基准差异
新增功能：按文件日期自动排序，支持长度为0的报文
"""

import re
import sys
from datetime import datetime
from typing import List, Tuple, Optional
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
from tkinter import ttk

# ASC文件头正则表达式
RE_DATE = re.compile(r'^date\s+(.+)$')
RE_BASE = re.compile(r'^base\s+(\w+)\s+timestamps\s+(\w+)$')
RE_VERSION = re.compile(r'^//\s+version\s+(.+)$')

# 修改：数据部分变为可选
RE_CAN_MSG = re.compile(r'^(\d+\.\d+)\s+(\d+)\s+([0-9A-Fa-fx]+)\s+(\w+)\s+(\w+)\s+(\d+)(?:\s+([0-9A-Fa-f\s]+))?$')


class AscFileInfo:
    """存储ASC文件信息"""
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.start_time: Optional[datetime] = None
        self.base_format: Optional[str] = None
        self.timestamp_type: Optional[str] = None
        self.version: Optional[str] = None
        self.messages: List[Tuple[float, str]] = []  # (timestamp, line)
        self.header_lines: List[str] = []
        self.offset_seconds: float = 0.0


class TextRedirector:
    """将stdout/stderr重定向到Tkinter文本控件"""
    def __init__(self, text_widget, tag="stdout"):
        self.text_widget = text_widget
        self.tag = tag

    def write(self, str):
        self.text_widget.config(state='normal')
        self.text_widget.insert('end', str, (self.tag,))
        self.text_widget.see('end')
        self.text_widget.config(state='disabled')
        self.text_widget.update()

    def flush(self):
        pass


class AscMergerGUI:
    """ASC合并工具图形界面"""
    def __init__(self, root):
        self.root = root
        self.root.title("ASC CAN报文合并工具V1.0 -- Mr.Guo")
        self.root.geometry("850x650")
        self.root.resizable(True, True)
        
        # 输入文件列表
        self.input_files: List[str] = []
        
        self.create_widgets()
        
        # 重定向stdout/stderr到日志框
        sys.stdout = TextRedirector(self.log_text, "stdout")
        sys.stderr = TextRedirector(self.log_text, "stderr")
        
    def create_widgets(self):
        """创建界面控件"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 输入文件区域
        input_frame = ttk.LabelFrame(main_frame, text="输入文件", padding="10")
        input_frame.grid(row=0, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(0, 10))
        
        # 文件列表
        self.file_listbox = tk.Listbox(input_frame, height=8, selectmode=tk.EXTENDED)
        self.file_listbox.grid(row=0, column=0, columnspan=4, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 滚动条
        scrollbar = ttk.Scrollbar(input_frame, orient=tk.VERTICAL, command=self.file_listbox.yview)
        scrollbar.grid(row=0, column=4, sticky=(tk.N, tk.S))
        self.file_listbox['yscrollcommand'] = scrollbar.set
        
        # 按钮
        ttk.Button(input_frame, text="添加文件", command=self.add_files).grid(row=1, column=0, pady=(5, 0))
        ttk.Button(input_frame, text="移除选中", command=self.remove_files).grid(row=1, column=1, pady=(5, 0))
        ttk.Button(input_frame, text="清空列表", command=self.clear_files).grid(row=1, column=2, pady=(5, 0))
        
        # 排序选项
        self.sort_by_date_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(input_frame, text="按文件日期自动排序", 
                        variable=self.sort_by_date_var,
                        command=self.update_file_listbox).grid(row=2, column=0, columnspan=2, 
                                                                sticky=tk.W, pady=(5, 0))
        
        # 输出文件区域
        output_frame = ttk.LabelFrame(main_frame, text="输出文件", padding="10")
        output_frame.grid(row=1, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(0, 10))
        
        self.output_path = tk.StringVar()
        ttk.Entry(output_frame, textvariable=self.output_path, width=60).grid(row=0, column=0, sticky=(tk.W, tk.E))
        ttk.Button(output_frame, text="浏览...", command=self.browse_output).grid(row=0, column=1, padx=(5, 0))
        
        # 操作按钮
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=2, column=0, columnspan=3, pady=(0, 10))
        
        ttk.Button(button_frame, text="开始合并", command=self.start_merge).grid(row=0, column=0, padx=5)
        ttk.Button(button_frame, text="退出", command=self.root.quit).grid(row=0, column=1, padx=5)
        
        # 日志区域
        log_frame = ttk.LabelFrame(main_frame, text="处理日志", padding="10")
        log_frame.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=15, state='disabled')
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        # 配置日志颜色
        self.log_text.tag_config("stdout", foreground="black")
        self.log_text.tag_config("stderr", foreground="red")
        
        # 进度条
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(main_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.grid(row=4, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(5, 0))
        
        # 状态栏
        self.status_var = tk.StringVar()
        self.status_var.set("就绪")
        status_bar = ttk.Label(main_frame, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W)
        status_bar.grid(row=5, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(5, 0))
        
        # 配置网格权重
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(3, weight=1)
        input_frame.columnconfigure(0, weight=1)
        output_frame.columnconfigure(0, weight=1)
        
    def add_files(self):
        """添加ASC文件"""
        files = filedialog.askopenfilenames(
            title="选择ASC文件",
            filetypes=[("ASC文件", "*.asc"), ("所有文件", "*.*")]
        )
        if files:
            # 添加到现有列表
            for file in files:
                if file not in self.input_files:
                    self.input_files.append(file)
            
            # 如果启用了自动排序，则按日期排序
            if self.sort_by_date_var.get():
                self.sort_files_by_date()
            
            # 更新显示
            self.update_file_listbox()
            
            self.status_var.set(f"已添加 {len(files)} 个文件，共 {len(self.input_files)} 个")
    
    def remove_files(self):
        """移除选中的文件"""
        selections = self.file_listbox.curselection()
        if not selections:
            messagebox.showwarning("提示", "请先选择要移除的文件")
            return
        
        # 倒序删除避免索引问题
        for index in reversed(selections):
            del self.input_files[index]
        
        # 重新显示
        self.update_file_listbox()
        self.status_var.set(f"剩余 {len(self.input_files)} 个文件")
    
    def clear_files(self):
        """清空文件列表"""
        if messagebox.askyesno("确认", "确定要清空所有文件吗？"):
            self.input_files.clear()
            self.file_listbox.delete(0, tk.END)
            self.status_var.set("已清空")
    
    def get_asc_date(self, file_path: str) -> Optional[datetime]:
        """从ASC文件提取日期"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                first_line = f.readline().strip()
                match = RE_DATE.match(first_line)
                if match:
                    time_str = match.group(1)
                    return datetime.strptime(time_str, "%a %b %d %I:%M:%S %p %Y")
        except Exception:
            pass
        return None
    
    def sort_files_by_date(self):
        """根据ASC文件日期对输入文件列表排序"""
        def get_date_key(file_path):
            date = self.get_asc_date(file_path)
            # 如果没有日期，返回最大值，让它排在最后
            return date if date else datetime.max
        
        self.input_files.sort(key=get_date_key)
    
    def update_file_listbox(self):
        """根据input_files更新列表框显示"""
        self.file_listbox.delete(0, tk.END)
        for file in self.input_files:
            date = self.get_asc_date(file)
            if date:
                date_str = date.strftime('%Y-%m-%d %H:%M:%S')
                display_text = f"[{date_str}]  {file}"
            else:
                date_str = "无日期"
                display_text = f"[{date_str:>19}]  {file}"
            self.file_listbox.insert(tk.END, display_text)
    
    def browse_output(self):
        """选择输出文件"""
        file = filedialog.asksaveasfilename(
            title="选择输出文件",
            defaultextension=".asc",
            filetypes=[("ASC文件", "*.asc"), ("所有文件", "*.*")]
        )
        if file:
            self.output_path.set(file)
            self.status_var.set(f"输出文件: {file}")
    
    def start_merge(self):
        """开始合并操作"""
        if not self.input_files:
            messagebox.showerror("错误", "请先添加输入文件")
            return
        
        output_file = self.output_path.get()
        if not output_file:
            messagebox.showerror("错误", "请先指定输出文件")
            return
        
        # 清空日志
        self.log_text.config(state='normal')
        self.log_text.delete(1.0, tk.END)
        self.log_text.config(state='disabled')
        
        # 如果未排序，先排序
        if self.sort_by_date_var.get():
            self.sort_files_by_date()
            self.update_file_listbox()
        
        # 运行合并
        self.status_var.set("正在合并...")
        self.progress_var.set(0)
        self.root.update()
        
        try:
            # 模拟进度条（实际合并很快）
            self.progress_var.set(10)
            self.root.update()
            
            # 调用合并函数
            success = self.merge_asc_files(self.input_files, output_file)
            
            if success:
                self.progress_var.set(100)
                self.status_var.set("合并完成！")
                messagebox.showinfo("成功", f"文件已合并到:\n{output_file}")
            else:
                self.progress_var.set(0)
                self.status_var.set("合并失败")
                
        except Exception as e:
            self.status_var.set("发生错误")
            messagebox.showerror("错误", f"合并过程中发生错误:\n{str(e)}")
            import traceback
            traceback.print_exc()
    
    def merge_asc_files(self, input_files: List[str], output_file: str) -> bool:
        """合并文件（完整实现）"""
        if not input_files:
            print("错误: 未指定输入文件", file=sys.stderr)
            return False
        
        # 步骤1: 解析所有文件
        print("正在解析ASC文件...")
        file_infos = []
        for idx, file_path in enumerate(input_files):
            print(f"  解析: {file_path} ({idx+1}/{len(input_files)})")
            info = self.parse_asc_header(file_path)
            if not info.messages:
                print(f"警告: 文件 {file_path} 不包含有效报文", file=sys.stderr)
            file_infos.append(info)
            self.progress_var.set(20 + idx * 20 / len(input_files))
            self.root.update()
        
        # 步骤2: 计算时间偏移
        print("\n计算时间偏移...")
        self.calculate_time_offsets(file_infos)
        self.progress_var.set(50)
        self.root.update()
        
        # 步骤3: 转换时间戳并收集所有报文
        print("\n转换时间戳并排序...")
        all_messages = []
        
        total_msgs = sum(len(info.messages) for info in file_infos)
        processed = 0
        
        for info in file_infos:
            offset = info.offset_seconds
            for timestamp, line in info.messages:
                if RE_CAN_MSG.match(line):
                    new_timestamp = timestamp + offset
                    match = RE_CAN_MSG.match(line)
                    parts = list(match.groups())
                    parts[0] = f"{new_timestamp:.6f}"
                    
                    # 修改：处理可能没有数据部分的情况
                    if parts[6] is None:  # 如果没有数据部分
                        new_line = " ".join(parts[:6])
                    else:
                        new_line = " ".join(parts)
                    
                    all_messages.append((new_timestamp, new_line))
                else:
                    all_messages.append((timestamp + offset, line))
                
                processed += 1
                if processed % 1000 == 0:
                    progress = 50 + 30 * processed / total_msgs
                    self.progress_var.set(min(progress, 80))
                    self.root.update()
        
        # 步骤4: 排序
        print(f"  共 {len(all_messages)} 行数据，正在排序...")
        all_messages.sort(key=lambda x: x[0])
        self.progress_var.set(85)
        self.root.update()
        
        # 步骤5: 写入输出文件
        print(f"\n写入输出文件: {output_file}")
        try:
            with open(output_file, 'w', encoding='utf-8') as f:
                if file_infos and file_infos[0].header_lines:
                    for line in file_infos[0].header_lines:
                        f.write(line + '\n')
                else:
                    f.write(f"date {datetime.now().strftime('%a %b %d %I:%M:%S %p %Y')}\n")
                    f.write("base hex timestamps absolute\n")
                    f.write("// version 7.0.0\n\n")
                
                prev_timestamp = -1.0
                for idx, (timestamp, line) in enumerate(all_messages):
                    if RE_CAN_MSG.match(line) and timestamp < prev_timestamp:
                        print(f"警告: 时间戳非递增 {timestamp:.6f} < {prev_timestamp:.6f}", file=sys.stderr)
                    f.write(line + '\n')
                    prev_timestamp = timestamp
                    
                    if idx % 1000 == 0:
                        progress = 85 + 10 * idx / len(all_messages)
                        self.progress_var.set(min(progress, 95))
                        self.root.update()
                
                f.write("End Triggerblock\n")
            
            self.progress_var.set(98)
            print("合并成功！")
            print(f"  输入文件数: {len(input_files)}")
            print(f"  输出总行数: {len(all_messages)}")
            if all_messages:
                print(f"  时间跨度: {all_messages[-1][0] - all_messages[0][0]:.3f} 秒")
            
            self.progress_var.set(100)
            return True
            
        except Exception as e:
            print(f"错误: 写入输出文件失败: {e}", file=sys.stderr)
            return False
    
    def parse_asc_header(self, file_path: str) -> AscFileInfo:
        """解析ASC文件头信息"""
        info = AscFileInfo(file_path)
        
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception as e:
            print(f"错误: 无法读取文件 {file_path}: {e}", file=sys.stderr)
            return info
        
        header_parsed = False
        
        for i, line in enumerate(lines):
            line = line.rstrip()
            
            if i < 20 and not header_parsed:
                if RE_DATE.match(line):
                    try:
                        time_str = RE_DATE.match(line).group(1)
                        info.start_time = datetime.strptime(time_str, "%a %b %d %I:%M:%S %p %Y")
                        info.header_lines.append(line)
                    except ValueError:
                        print(f"警告: 无法解析日期格式 '{line}', 将使用相对时间", file=sys.stderr)
                        info.header_lines.append(line)
                elif RE_BASE.match(line):
                    match = RE_BASE.match(line)
                    info.base_format = match.group(1)
                    info.timestamp_type = match.group(2)
                    info.header_lines.append(line)
                elif RE_VERSION.match(line):
                    info.version = RE_VERSION.match(line).group(1)
                    info.header_lines.append(line)
                elif line.strip() == '' and i < 5:
                    info.header_lines.append(line)
                elif line.startswith('//') and i < 5:
                    info.header_lines.append(line)
                elif RE_CAN_MSG.match(line):
                    header_parsed = True
                    timestamp = float(RE_CAN_MSG.match(line).group(1))
                    info.messages.append((timestamp, line))
                else:
                    header_parsed = True
                    info.messages.append((0.0, line))
            else:
                if RE_CAN_MSG.match(line):
                    timestamp = float(RE_CAN_MSG.match(line).group(1))
                    info.messages.append((timestamp, line))
                elif line.strip() == 'End Triggerblock':
                    break
                else:
                    info.messages.append((0.0, line))
        
        return info
    
    def calculate_time_offsets(self, file_infos: List[AscFileInfo]) -> None:
        """计算时间偏移"""
        if not file_infos:
            return
        
        base_info = file_infos[0]
        base_time = base_info.start_time
        
        if base_time is None:
            print("警告: 第一个文件没有有效的起始时间，将使用原始时间戳", file=sys.stderr)
            return
        
        for info in file_infos:
            if info.start_time is not None and info != base_info:
                time_diff = (info.start_time - base_time).total_seconds()
                info.offset_seconds = time_diff
                print(f"文件 {info.filepath} 时间偏移: {time_diff:.6f} 秒")


def main():
    """启动GUI应用"""
    root = tk.Tk()
    app = AscMergerGUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
