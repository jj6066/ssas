

import os
import cv2
import numpy as np
import matplotlib.pyplot as plt
from PIL import Image
from PIL import ImageDraw, ImageFont
import math
import random
from datetime import datetime
# import googlemaps
import sqlite3
import mydb
import myearth
import myclass
from myclass import myKcf
import myearth as er
from os.path import exists
import shutil
import folium

import folium

from bokeh.document import Document
from bokeh.embed import file_html
from bokeh.models import (BoxSelectTool, Circle, ColumnDataSource, GMapOptions,
                          GMapPlot, Label, LinearAxis, MercatorTicker,
                          MercatorTickFormatter, PanTool, WheelZoomTool)
from bokeh.util.browser import view
from bokeh.io import show
from bokeh.plotting import gmap, figure, show, output_file
from bokeh.sampledata.iris import flowers



os.environ["GOOGLE_API_KEY"] = "AIzaSyAmpiWeUfzzRoQEa2UqQ-vM0TPNg-E1dxQ"

class Line:
    def __init__(self, point1, point2):
        self.point1 = point1
        self.point2 = point2
        self.slope = self.calculate_slope()

    def calculate_slope(self):
        x1, y1 = self.point1
        x2, y2 = self.point2
        if x2 - x1 != 0:
            return (y2 - y1) / (x2 - x1)
        else:
            return float('inf')  # 垂直线的斜率为无穷大

    def perpendicular_line_points(self, point):
        x, y = point
        if self.slope != 0:
            perpendicular_slope = -1 / self.slope
        else:
            perpendicular_slope = float('inf')  # 垂直线的斜率为无穷大
        perpendicular_line = lambda x: perpendicular_slope * (x - self.point1[0]) + self.point1[1]
        return [(x, int(perpendicular_line(x))) for x in range(min(self.point1[0], self.point2[0]), max(self.point1[0], self.point2[0]) + 1)]

#在每一帧影像上画座标框



def draw_rect(imagename, out_image, rt):
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    imDraw.rectangle([rt[0], rt[1], rt[2], rt[3]], fill=None, outline='blue', width=2)
    im_clone.save(out_image)


def draw_frames(tablename, aerial_image, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, draw_threshold, cur, conn):
    sql = "select max(id) from %s order by id, top" % tablename
    cur.execute(sql)
    max_frames = cur.fetchone()[0]
    color_table = myclass.create_random_color_table(4000)
    for frameid in range(max_frames + 1):
            print("current/ totals:", frameid, max_frames)
            imagename = src_image_path + "%03d.jpg" % frameid
            outname = out_path + "%03d.jpg" % frameid
            shutil.copyfile(imagename, outname)
            draw_video1(tablename, imagename, out_path, frameid, fontname, color_table, bseq, draw_threshold, cur)

def draw_flags(tablename, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, flagno, cur):
    sql = "select * from %s order by id, top" %tablename
    cur.execute(sql)
    ss = cur.fetchall()
    color_table = myclass.create_random_color_table(4000)
    frameid = 0
    frames = mydb.record_to_frames(ss)
    for frame in frames:
        frameid = frames.index(frame)
        if len(frame) == 0:
            imagename = src_image_path + "%03d.jpg" % frameid
            outname = out_path + "%03d.jpg" % frameid
            strcmd = "cp %s %s" %(imagename, outname)
            os.system(strcmd)
            continue
        frameid = frame[0][0]

        print("current/totals", frameid, len(frames))
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_flag_video(tablename, imagename, out_path, frameid, fontname, color_table, bseq, flagno, cur)
        if mode == "blank":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "aerial":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_aerial(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "curve":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_curve(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
def draw_each_frame_fromdb(aerial_background, out_path_aerial, src_image_path, dbname):
    # count of frames
    conn = sqlite3.connect(dbname)
    cur = conn.cursor()
    sql = "select max(id) from frames"
    cur.execute(sql)
    max_frame = cur.fetchone()
    ref_image = Image.open(aerial_background)
    max_x = ref_image.width - 1
    max_y = ref_image.height - 1
    for i in range(max_frame[0]):
        src_image = src_image_path + "scene_%03d.jpg" % i
        aer_image = out_path_aerial + "scene_%03d.jpg" % i
        im_src = Image.open(src_image)
        im_aer = Image.open(aerial_background)
        im_draw = ImageDraw.Draw(im_aer)
        for x in range(max_x):
            rows = []
            sql = "select * from aerialdata where x= %d order by y" % x
            cur.execute(sql)
            rows = cur.fetchall()
            for y in range(max_y):
                col = rows[y]
                print("draw frame:", i, "x,y=", x, y, "max x, y=", max_x, max_y)
                image_x = col[4]
                image_y = col[5]
                pixel_value = im_src.getpixel((image_x, image_y))
                im_draw.point((x,y), pixel_value)
            im_aer.save(aer_image)
    a = 1

#画每一帧的仿射空拍图。底图
def draw_each_frame(aerial_background, out_path_aerial, src_image_path, cur, conn):
    # count of frames
    sql = "select max(id) from frames"
    cur.execute(sql)
    max_frame = cur.fetchone()
    ref_image = Image.open(aerial_background)
    max_x = ref_image.width - 1
    max_y = ref_image.height - 1
    green_color = (0,255,0)
    ref_table = []
    for x in range(max_x):
        sql = "select * from aerialdata where x= %d order by y" % x
        cur.execute(sql)
        cols = cur.fetchall()
        ref_table.append(cols)
    for i in range(max_frame[0]):
        src_image = src_image_path + "%03d.jpg" % i
        aer_image = out_path_aerial + "%03d.jpg" % i
        im_src = Image.open(src_image)
        im_aer = Image.open(aerial_background)
        im_draw = ImageDraw.Draw(im_aer)
        for x in range(max_x):
            for y in range(max_y):
                col = ref_table[x][y]
                print("draw frame:", i, "x,y=", x, y, "max x, y=", max_x, max_y)
                image_x = col[4]
                image_y = col[5]
                pixel_value = im_src.getpixel((image_x, image_y))
                im_draw.point((x,y), pixel_value)
            im_aer.save(aer_image)
    a = 1


#画出一帧影像的空拍图
def draw_video(tablename, imagename, out_path, frameid, fontname, color_table, bshowid, cur):
    font = ImageFont.truetype(fontname, 30)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    imDraw = ImageDraw.ImageDraw(im_clone)
    seq_flag = 1
    for row in rows:
        classid = row[1]
        hr = classid >=1 and classid <= 8
        # if row[16] == -1:
        #      continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]

        flag = row[16]
        classid = row[1]
        if flag <= 0 and classid == -1:
            continue
        color_index = flag % 4000
        right = left + width
        bottom = top + height
        ct_x = int(left + (width*0.5))
        ct_y = int(top + (height*0.5))
        first_pt = (left, top)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)

        fill_color = color_table[color_index]
        if bshowid:
            id_text = "%d" % flag
            imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=4)
        imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=4)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def draw_aerial(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur):
    font = ImageFont.truetype(fontname, 60)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    imDraw = ImageDraw.ImageDraw(im_clone)
    seq_flag = 1
    for row in rows:
        classid = row[1]
        ct_x = row[9]
        ct_y = row[10]
        flag = row[16]
        first_pt = (ct_x, ct_y)
        colorindex = flag % len(color_table)
        fill_color = color_table[colorindex]
        if bseq:
            id_text = "%d" % seq_flag
        else:
            id_text = "%d" % flag
        imDraw.point(first_pt, fill=car_color)
        imDraw.text(first_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur):
    font = ImageFont.truetype(fontname, 40)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    width = im.width
    height = im.height
    im_clone = Image.new('RGB', (width, height), color='black')
    # im_clone = im_white.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    seq_flag = 1
    for row in rows:
        classid = row[1]
        # hr = classid >=1 and classid <= 8
        # if not hr:
        #     continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        flag = row[16]
        right = left + width
        bottom = top + height
        ct_x = int(left + (width*0.5))
        ct_y = int(top + (height*0.5))
        first_pt = (left, top)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)
        fill_color = color_table[flag]
        if bseq:
            id_text = "%d" % seq_flag
        else:
            id_text = "%d" % flag
        # imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        # imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def draw_frames1(tablename, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, cur):
    sql = "select * from frames order by id, top"
    cur.execute(sql)
    ss = cur.fetchall()
    color_table = myclass.create_random_color_table(4000)
    frameid = 0
    frames = mydb.record_to_frames(ss)
    for frame in frames:
        frameid = frames.index(frame)
        if len(frame) == 0:
            imagename = src_image_path + "%03d.jpg" % frameid
            outname = out_path + "%03d.jpg" % frameid
            strcmd = "cp %s %s" %(imagename, outname)
            os.system(strcmd)
            continue
        frameid = frame[0][0]

        print("current/totals", frameid, len(frames))
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_video1(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "blank":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "aerial":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_aerial(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)

#已frames 为座标
def draw_curve(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur):
    font = ImageFont.truetype(fontname, 40)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    width = im.width
    height = im.height
    im_clone = Image.new('RGB', (width, height), color='black')
    # im_clone = im_white.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    seq_flag = 1
    for row in rows:
        classid = row[1]
        # hr = classid >=1 and classid <= 8
        # if not hr:
        #     continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        flag = row[16]
        right = left + width
        bottom = top + height
        ct_x = int(left + (width*0.5))
        ct_y = int(top + (height*0.5))
        first_pt = (left, top)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)
        fill_color = color_table[flag]
        if bseq:
            id_text = "%d" % seq_flag
        else:
            id_text = "%d" % flag
        # imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        # imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def draw_flags(tablename, src_path, home_path, fontname, bseg, imagetype, cur):
    # sql = "select * from %s order by flag" %tablename
    # cur.execute(sql)
    # rows = cur.fetchall()
    flags = mydb.record_to_flags(tablename, cur)
    for flag in flags:
        flagid = flag[0][16]
        out_path = home_path + "flag_%d/" %flagid
        if not exists(out_path):
            os.mkdir(out_path)
        draw_flag_video(tablename, src_path, out_path, fontname, bseg, flagid, cur)


def draw_flag_video(tablename, src_path, out_path, fontname, bseq, flag, cur):
    font = ImageFont.truetype(fontname, 30)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    strsql = "select * from %s where flag =%d order by id" % (tablename, flag)
    cur.execute(strsql)
    rows = cur.fetchall()
    blue_color = (255, 0, 0)
    seq_flag = 1
    for row in rows:
        frameid = row[0]
        src_image = src_path + "%03d.jpg" % frameid
        out_image = out_path + "%03d.jpg" % frameid
        im = Image.open(src_image)
        im_clone = im.copy()
        imDraw = ImageDraw.ImageDraw(im_clone)
        classid = row[1]
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        flag = row[16]
        right = left + width
        bottom = top + height
        ct_x = int(left + (width*0.5))
        ct_y = int(top + (height*0.5))
        first_pt = (left, top)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)
        fill_color = car_color
        id_text = "%d" % frameid
        imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1
        print("frame:", frameid)
        im_clone.save(out_image)


def draw_flag_track(tablename, aerial_image, video_image, out_path, fontname, imagetype, flagid, cur):
    font = ImageFont.truetype(fontname, 30)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)
    rect_radius = 10
    sql = "select * from %s where flag=%d order by id" %(tablename, flagid)
    cur.execute(sql)
    rows = cur.fetchall()

    if imagetype == "video":
        im = Image.open(video_image)
        out_image = out_path + "video-%d.jpg" % flagid
    if imagetype == "aerial":
        im = Image.open(aerial_image)
        out_image = out_path + "aerial-%d.jpg" % flagid
    imDraw = ImageDraw.ImageDraw(im)
    for row in rows:
        frameid = row[0]
        classid = row[1]
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        aer_x = row[9]
        aer_y = row[10]
        flag = row[16]

        right = left + width
        bottom = top + height
        ct_x = int(left + (width*0.5))
        ct_y = int(top + (height*0.5))
        width_ct = ct_x + 5
        height_ct = ct_y + 5
        if imagetype == "video":
            first_pt = (left, top)
            last_pt = (right, bottom)
            center_pt = (ct_x, ct_y)
        if imagetype == "aerial":
            first_pt = (ct_x - rect_radius, ct_y - rect_radius)
            last_pt = (ct_x + rect_radius, ct_y + rect_radius)
            center_pt = (aer_x, aer_y)

        fill_color = car_color
        id_text = "%d" % frameid
        # imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        # imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle([center_pt[0], center_pt[1], center_pt[0] + rect_radius, center_pt[1] + rect_radius], fill='green', outline='white', width=1)
    im.save(out_image)

def plot_flags(tablename, aerial_background, video_background, out_path, fontname, flagid, cur, conn):
    if flagid != -1:
        draw_flag_track(tablename, aerial_background, video_background, out_path, fontname, "aerial", flagid, cur)
        draw_flag_track(tablename, aerial_background, video_background, out_path, fontname, "video", flagid, cur)
        return
    flags = mydb.record_to_flags(tablename, cur, conn)
    for flag in flags:
        id = flag[0][16]
        # draw_flag_track(tablename, aerial_background, video_background, out_path, fontname, "aerial", id, cur)
        draw_flag_track(tablename, aerial_background, video_background, out_path, fontname, "video", id, cur)

def draw_frames_id(tablename, aerial_image, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, cur, conn):
    sql = "select max(id) from frames"
    cur.execute(sql)
    total_frame = cur.fetchone()[0]
    sql = "select * from %s order by id, top" %tablename
    cur.execute(sql)
    ss = cur.fetchall()
    color_table = myclass.create_random_color_table(4000)
    frameid = 0
    frames = mydb.record_to_frames(tablename, cur, conn)
    for frameid in range(total_frame):
        imagename = src_image_path + "%03d.jpg" % frameid
        outname = out_path + "%03d.jpg" % frameid
        shutil.copyfile(imagename, outname)
        for frame in frames:
            if len(frame) == 0:
                continue
            if frame[0][0] != frameid:
                continue
            else:
                break
        print("current/totals", frameid, total_frame)
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_video(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "blank":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "aerial":
            imagename = aerial_image
            draw_aerial(tablename, imagename, src_path_aerial, frameid, fontname, color_table, bseq, cur)
        if mode == "curve":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_curve(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)

def draw_frames_id(tablename, aerial_image, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, cur, conn):
    sql = "select max(id) from %s" %tablename
    cur.execute(sql)
    total_frame = cur.fetchone()[0]
    # sql = "select * from %s order by id, top" %tablename
    # cur.execute(sql)
    # ss = cur.fetchall()
    color_table = myclass.create_random_color_table(4000)
    frameid = 0
    frames = mydb.record_to_frames(tablename, cur, conn)
    for frameid in range(total_frame):
        imagename = src_image_path + "%03d.jpg" % frameid
        outname = out_path + "%03d.jpg" % frameid
        shutil.copyfile(imagename, outname)
        for frame in frames:
            if len(frame) == 0:
                continue
            if frame[0][0] != frameid:
                continue
            else:
                break
        print("current/totals", frameid, total_frame)
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_video(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "blank":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "aerial":
            imagename = aerial_image
            draw_aerial(tablename, imagename, src_path_aerial, frameid, fontname, color_table, bseq, cur)
        if mode == "curve":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_curve(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)

def draw_video1(tablename, imagename, out_path, frameid, fontname, color_table, bshowid, draw_threshold, cur):
    font = ImageFont.truetype(fontname, 40)
    width_line = 5
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    imDraw = ImageDraw.ImageDraw(im_clone)
    seq_flag = 1
    for row in rows:
        classid = row[1]
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        confidence = row[6]
        # if classid !=3 or classid != 6 or classid != 8 or classid !=10:
        #     continue
        if confidence < draw_threshold:
            continue
        if tablename.lower() != "frames":
            flag = row[16]
            color_index = flag % 4000
        else:
            color_index = classid
        right = left + width
        bottom = top + height
        # ct_x = int(left + (width*0.5))
        # ct_y = int(top + (height*0.5))
        ct_x = left
        ct_y = top
        first_pt = (left, top)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)

        fill_color = color_table[color_index]
        if tablename.lower() != "frames":
            if bshowid:
                id_text = "%d" % flag
                imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        if not bshowid:
            id_text = "%d" % classid
            imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        # imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill=None, outline=fill_color, width=width_line)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)


def draw_frames_flag(tablename, aerial_image, root_path, src_image_path, src_path_aerial, out_path, fontname, bseq, mode, video_info, frameno, cur, conn):
    sql = "select max(id) from %s" %tablename
    cur.execute(sql)
    total_frame = cur.fetchone()[0]
    sql = "select * from %s order by id, top" %tablename
    cur.execute(sql)
    ss = cur.fetchall()
    color_table = myclass.create_random_color_table(4000)
    frameid = 0
    frames = mydb.record_to_frames(tablename, cur, conn)
    if mode == "symbol_info" or mode == "aerial_info" or mode == "aerial":
        flags = mydb.record_to_flags("obj_detail", cur, conn)
    for frameid in range(total_frame):
        if frameno != -1:
            if frameid >= frameno:
                return
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            outname = out_path + "%03d.jpg" % frameid
            shutil.copyfile(imagename, outname)
        for frame in frames:
            if len(frame) == 0:
                continue
            if frame[0][0] != frameid:
                continue
            else:
                break
        print("current/totals", frameid, total_frame)
        if mode == "video":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_label(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "blank":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_blank(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "aerial":
            out_path = src_path_aerial
            if not exists(out_path):
                os.mkdir(out_path)
            imagename = aerial_image
            outname = out_path + "%03d.jpg" % frameid
            shutil.copyfile(imagename, outname)
            draw_label_aerial(tablename, outname, root_path, out_path, frameid, fontname, color_table, bseq, video_info, flags, cur)
        if mode == "aerial_info":
            imagename = aerial_image
            out_path = src_path_aerial + "info/"
            if not exists(out_path):
                os.mkdir(out_path)

            draw_label_aerial_with_info(tablename, imagename, out_path, frameid, fontname, color_table, bseq, video_info, cur)
        if mode == "curve":
            imagename = src_path_aerial + "%03d.jpg" % frameid
            draw_curve(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)
        if mode == "symbol_info":
            imagename = aerial_image
            out_path = src_image_path + "info/"
            if not exists(out_path):
                os.mkdir(out_path)
            draw_symbol_aerial_with_info(tablename, imagename, root_path, out_path, frameid, fontname, color_table, bseq, video_info, flags, cur)
        if mode == "sequence":
            imagename = src_image_path + "%03d.jpg" % frameid
            draw_sequence(tablename, imagename, out_path, frameid, fontname, color_table, bseq, cur)


def draw_label(tablename, imagename, out_path, frameid, fontname, color_table, bshowid, cur):
    font = ImageFont.truetype(fontname, 20)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    imDraw = ImageDraw.ImageDraw(im_clone)
    seq_flag = 1
    extension = 5
    for row in rows:
        classid = row[1]
        hr = classid >=1 and classid <= 8
        if row[16] == -1:
             continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        if tablename.lower() != "frames":
            flag = row[16]
            color_index = flag % 4000
        else:
            color_index = 0
        right = left + 20
        bottom = top + 20 + extension
        # ct_x = int(left + (width*0.5))
        # ct_y = int(top + (height*0.5))
        ct_x = left
        ct_y = top

        first_pt = (left - extension, top - extension)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)

        fill_color = color_table[color_index]
        if tablename.lower() != "frames":
            if bshowid:
                id_text = "%d" % flag
                imDraw.text(center_pt, id_text, fill='yellow', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle((first_pt, last_pt), fill=None, outline=fill_color, width=2)
        # imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def draw_label_aerial(tablename, imagename, root_path, out_path, frameid, fontname, color_table, show_tarj, video_info, flags, cur):
    font = ImageFont.truetype(fontname, 120)
    font_info = ImageFont.truetype(fontname, 50)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)
    car_image = root_path + "car.png"
    moto_image = root_path + "motorcycle.png"
    im_car = Image.open(car_image)
    im_moto = Image.open(moto_image)
    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    out_image = out_path + "%03d.jpg" % frameid
    imsrc = Image.open(imagename)

    srcWidth = imsrc.width
    srcHeight = imsrc.height
    im = Image.new("RGB", size=(srcWidth, srcHeight), color = (0, 255, 0))

    # im.paste(imsrc)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)

    imDraw = ImageDraw.ImageDraw(im_clone)
    imDraw.rectangle(((0, 0), (srcWidth, srcHeight)), fill="blue", outline='green', width=4)
    seq_flag = 1
    extension = 20
    rect_size = 80
    text_x = srcWidth + 50
    text_y = 20
    scale_y = 50
    flagid = 0
    for row in rows:
        classid = row[1]
        hr = classid >=1 and classid <= 8
        if classid == -1:
             continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        aer_x = row[9]
        aer_y = row[10]
        lat = row[11]
        lon = row[12]
        if tablename.lower() != "frames":
            flagid = row[16]
            color_index = flagid % 4000
        else:
            color_index = 0
        left = aer_x - extension
        top = aer_y - extension
        right = left + rect_size
        bottom = top + rect_size + extension

        center_pt = (aer_x, aer_y)
        first_pt = (left , top)
        last_pt = (right, bottom)
        bottom_pt = (left, top+64)
        fill_color = color_table[color_index]
        id_text = "%d" % flagid
        if classid == 3:
            id_info = "car id: %d, (%f, %f)" %(flagid, lat, lon)
            im_clone.paste(im_car, (left, top))
            # imDraw.rectangle((first_pt, last_pt), fill='green', outline='red', width=4)
            imDraw.text(bottom_pt, id_text, fill='red', font=font_info, anchor=None, spacing=0, align="left")

        if classid == 4:
            id_info = "moto id: %d, (%f, %f)" % (flagid, lat, lon)
            im_clone.paste(im_moto, (left, top))
            imDraw.text(bottom_pt, id_text, fill='red', font=font_info, anchor=None, spacing=0, align="left")


        pt_info = (text_x, text_y)
        imDraw.text(pt_info, id_info, fill='red', font=font_info, anchor=None, spacing=0, align="left")
        text_y = text_y + scale_y
        seq_flag = seq_flag + 1
        if show_tarj:
            color_line = myclass.random_color()
            draw_flag_tarj(flagid, flags, color_line, imDraw)
    im_clone.save(out_image)


def draw_label_aerial_with_info(tablename, imagename, out_path, frameid, fontname, color_table, bseq, video_info, cur):
    font = ImageFont.truetype(fontname, 40)
    font_info = ImageFont.truetype(fontname, 20)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    out_image = out_path + "%03d.jpg" % frameid
    imsrc = Image.open(imagename)

    srcWidth = imsrc.width
    srcHeight = imsrc.height
    im = Image.new("RGB", size=(srcWidth*4, srcHeight), color = (0, 255, 0))

    # im.paste(imsrc)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)

    imDraw = ImageDraw.ImageDraw(im_clone)
    imDraw.rectangle(((0, 0), (srcWidth, srcHeight)), fill="blue", outline='green', width=4)
    seq_flag = 1
    extension = 20
    rect_size = 80
    text_x = srcWidth + 50
    text_y = 20
    scale_y = 50
    for row in rows:
        classid = row[1]
        hr = classid >=1 and classid <= 8
        if row[16] == -1:
             continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        aer_x = row[9]
        aer_y = row[10]
        lat = row[11]
        lon = row[12]
        if tablename.lower() != "frames":
            flag = row[16]
            color_index = flag % 4000
        else:
            color_index = 0
        left = aer_x - extension
        top = aer_y - extension
        right = left + rect_size
        bottom = top + rect_size + extension

        center_pt = (aer_x, aer_y)
        first_pt = (left , top)
        last_pt = (right, bottom)

        fill_color = color_table[color_index]
        id_text = "%d" % flag
        if classid == 3:
            id_info = "car id: %d, (%f, %f)" %(flag, lat, lon)
            imDraw.rectangle((first_pt, last_pt), fill='green', outline='red', width=4)
            imDraw.text(center_pt, id_text, fill='white', font=font, anchor=None, spacing=0, align="left")

        if classid == 4:
            id_info = "moto id: %d, (%f, %f)" % (flag, lat, lon)
            imDraw.rectangle((first_pt, last_pt), fill='red', outline='green', width=4)
            imDraw.text(center_pt, id_text, fill='white', font=font, anchor=None, spacing=0, align="left")


        pt_info = (text_x, text_y)
        imDraw.text(pt_info, id_info, fill='red', font=font, anchor=None, spacing=0, align="left")
        text_y = text_y + scale_y
        # imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1

    # draw video info
    info_x = text_x
    info_y = int(im_clone.height* 4 *0.2)
    info_text = "Position: " +  video_info['position']
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "begin_time: " + video_info['begin_time']
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "total_frame: " + str(video_info['sizes'])
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "frame/second: " + str(myclass.round_int(video_info['fps']))
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "current_frame: " + str(frameid) + "  vehicle count:" + str(len(rows))
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50

    im_clone.save(out_image)


def draw_symbol_aerial_with_info(tablename, imagename, root_path, out_path, frameid, fontname, color_table, show_tarj, video_info, flags, cur):
    font = ImageFont.truetype(fontname, 50)
    font_info = ImageFont.truetype(fontname, 60)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)
    car_image = root_path + "car.png"
    moto_image = root_path + "motorcycle.png"
    im_car = Image.open(car_image)
    im_moto = Image.open(moto_image)
    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    out_image = out_path + "%03d.jpg" % frameid
    imsrc = Image.open(imagename)

    srcWidth = imsrc.width
    srcHeight = imsrc.height
    im = Image.new("RGB", size=(srcWidth*2, srcHeight), color = (0, 255, 0))

    # im.paste(imsrc)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)

    imDraw = ImageDraw.ImageDraw(im_clone)
    imDraw.rectangle(((0, 0), (srcWidth, srcHeight)), fill="blue", outline='green', width=4)
    seq_flag = 1
    extension = 20
    rect_size = 80
    text_x = srcWidth + 50
    text_y = 20
    scale_y = 50
    flagid = 0
    for row in rows:
        classid = row[1]
        hr = classid >=1 and classid <= 8
        if classid == -1:
             continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        aer_x = row[9]
        aer_y = row[10]
        lat = row[11]
        lon = row[12]
        if tablename.lower() != "frames":
            flagid = row[16]
            color_index = flagid % 4000
        else:
            color_index = 0
        left = aer_x - extension
        top = aer_y - extension
        right = left + rect_size
        bottom = top + rect_size + extension

        center_pt = (aer_x, aer_y)
        first_pt = (left , top)
        last_pt = (right, bottom)
        bottom_pt = (left, top+64)
        fill_color = color_table[color_index]
        id_text = "%d" % flagid
        if classid == 3:
            id_info = "car id: %d, (%f, %f)" %(flagid, lat, lon)
            im_clone.paste(im_car, (left, top))
            # imDraw.rectangle((first_pt, last_pt), fill='green', outline='red', width=4)
            imDraw.text(bottom_pt, id_text, fill='red', font=font_info, anchor=None, spacing=0, align="left")

        if classid == 4:
            id_info = "moto id: %d, (%f, %f)" % (flagid, lat, lon)
            im_clone.paste(im_moto, (left, top))
            imDraw.text(bottom_pt, id_text, fill='red', font=font_info, anchor=None, spacing=0, align="left")


        pt_info = (text_x, text_y)
        imDraw.text(pt_info, id_info, fill='red', font=font_info, anchor=None, spacing=0, align="left")
        text_y = text_y + scale_y
        seq_flag = seq_flag + 1
        if show_tarj:
            color_line = myclass.random_color()
            draw_flag_tarj(flagid, flags, color_line, imDraw)

    # draw video info
    info_x = text_x
    info_y = int(im_clone.height* 3 *0.2)
    info_text = "Position: " + video_info['position']
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "begin_time: " + video_info['begin_time']
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "total_frame: " + str(video_info['sizes'])
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "frame/second: " + str(video_info['fps'])
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50
    info_text = "frame no: " + str(frameid) + "   vehicle count:" + str(len(rows))
    imDraw.text((info_x, info_y), info_text, fill='black', font=font, anchor=None, spacing=0, align="left")
    info_y = info_y + 50


    im_clone.save(out_image)

def draw_flag_tarj(flagid, flags, color_line, imDraw):
    flag = flags[flagid - 1]
    cts1 = []
    for car in flag:
        aer_x = car[8]
        aer_y = car[9]
        pt = (aer_x, aer_y)
        cts1.append(pt)

    imDraw.line(cts1, fill=color_line, width=4,joint="curve")

def draw_sequence(tablename, imagename, out_path, frameid, fontname, color_table, bshowid, cur):
    font = ImageFont.truetype(fontname, 40)
    car_color = (255, 255, 0)
    moto_color = (128, 0, 128)

    # strsql = "select * from %s where id =%d and direction='static' order by top" % (tablename, frameid)
    strsql = "select * from %s where id =%d order by top" % (tablename, frameid)
    cur.execute(strsql)
    rows = cur.fetchall()
    im = Image.open(imagename)
    im_clone = im.copy()
    imDraw = ImageDraw.ImageDraw(im_clone)
    blue_color = (255, 0, 0)
    out_image = out_path + "%03d.jpg" % frameid
    imDraw = ImageDraw.ImageDraw(im_clone)
    seq_flag = 1
    extension = 5
    for row in rows:
        classid = row[1]
        # if row[16] == -1:
        #      continue
        left = row[2]
        top = row[3]
        width = row[4]
        height = row[5]
        if tablename.lower() != "frames":
            flag = row[16]
            color_index = flag % 4000
        else:
            color_index = 0
        right = int(left + width)
        bottom = top + height
        # ct_x = int(top + (height*0.5))
        # ct_y = int(top + (height*0.5))
        ct_x = row[7]
        ct_y = row[8]

        first_pt = (left- extension, top - extension)
        last_pt = (right, bottom)
        center_pt = (ct_x, ct_y)

        fill_color = color_table[color_index]
        if tablename.lower() != "frames":
            if bshowid:
                id_text = row[17]
                if id_text == None:
                    id_text = "new"
                imDraw.text(center_pt, id_text, fill='red', font=font, anchor=None, spacing=0, align="left")
        imDraw.rectangle((first_pt, last_pt), fill=None, outline= 'white', width=4)
        # imDraw.rectangle([ct_x, ct_y, ct_x+3, ct_y+3], fill='green', outline='white', width=1)
        seq_flag = seq_flag + 1
    im_clone.save(out_image)

def combine(home_path, dir1, dir2, out_path, cur):
    sql = "select max(id) from carlist"
    cur.execute(sql)
    maxframeid = cur.fetchone()[0]
    frameid = 0
    for i in range(maxframeid):
        first1 = home_path + dir1 + "%03d.jpg"%i
        first2 = home_path + dir2 + "%03d.jpg"%i
        if not exists(first1) or not exists(first2):
            continue
        outfile = out_path + "%03d.jpg"%i
        print(outfile)
        image1 = cv2.imread(first1)
        image2 = cv2.imread(first2)
        height1 = image1.shape[0]
        height2 = image2.shape[0]
        merged_height = max(image1.shape[0], image2.shape[0])
        if height1 < merged_height:
            ratio = merged_height / height1
            newwidth = int(image1.shape[1] * ratio)
            image1 = cv2.resize(image1, (newwidth, merged_height), interpolation=cv2.INTER_CUBIC)
        else:
            ratio = merged_height / height2
            newwidth = int(image2.shape[1] * ratio)
            image2 = cv2.resize(image2, (newwidth, merged_height), interpolation=cv2.INTER_CUBIC)
        im_hstack = np.hstack((image1, image2))
        cv2.imwrite(outfile, im_hstack)

def draw_map(tablename, root_path, home_path, out_path, video_info, frameno, pt_location, cur, conn):

    sql = "select max(flag) from %s" %tablename
    cur.execute(sql)
    maxflagid = cur.fetchone()[0]
    htmldir = home_path + "html/"
    if not exists(htmldir):
        os.mkdir(htmldir)
    bexit= False
    for i in range(1,maxflagid+1):
        fmap = folium.Map(location=pt_location, zoom_start=15)
        htmlfile = htmldir + "flag-%03d.html"%i
        sql = "select * from %s where flag=%d order by flag, id" % (tablename, i)
        cur.execute(sql)
        rows = cur.fetchall()
        for row in rows:
            lat = row[10]
            lon = row[11]
            pt = [lat, lon]
            tips = "id_%lf-%lf" % (lat, lon)
            folium.Marker(location=pt, popup=tips).add_to(fmap)
            bexit = True
        fmap.save(htmlfile)


def drawlines(imagename, outimage, lefts, tops, rights, bottoms,centroid, geo_center, color_horn, color_vert):
   imsrc = Image.open(imagename)
   pt = (imsrc.width, imsrc.height)
   imdraw = ImageDraw.ImageDraw(imsrc)
   for i in lefts:
       imdraw.point(i, fill=color_horn)
   for i in tops:
       imdraw.point(i, fill=color_vert)
   for i in rights:
       imdraw.point(i, fill=color_horn)
   for i in bottoms:
       imdraw.point(i, fill=color_vert)
   if centroid != 0:
       pt1 = (centroid[0] -5, centroid[1] -5)
       pt2 = (centroid[0] +5, centroid[1] +5)
       imdraw.rectangle((pt1, pt2), fill='yellow', width=5)
   if geo_center !=0:
       pt1 = (geo_center[0] -5, geo_center[1] -5)
       pt2 = (geo_center[0] +5, geo_center[1] +5)
       imdraw.rectangle((pt1, pt2), fill='green', width=5)

   imsrc.save(outimage)
   return pt

def drawline(imagename, outimage, lines, color):
   imsrc = Image.open(imagename)
   pt = (imsrc.width, imsrc.height)
   imdraw = ImageDraw.ImageDraw(imsrc)
   for i in lines:
       imdraw.point(i, fill=color)
   imsrc.save(outimage)
   return pt
def plot(lat, lng, api_key, title, bokeh_width, bokeh_height, htmlfile, zoom=32, map_type='hybrid'):
    if htmlfile != "":
        output_file(htmlfile)
    gmap_options = GMapOptions(lat=lat, lng=lng, map_type=map_type, zoom=zoom)
    p = gmap(api_key, gmap_options, title=title, width=bokeh_width, height=bokeh_height)
    #show(p)
    return p
def draw_in_googlemap(tablename, root_path, home_path, out_path, video_info, temp_html, pt_lbe, cur, conn):
    flags = mydb.record_to_flags(tablename, cur, conn)
    if flags == None:
        return
    color_table = myclass.create_random_color_table(4000)
    map_width, map_height = 1680, 1050
    api_key = os.environ['GOOGLE_API_KEY']
    htmldir = home_path + "html/"
    if not exists(htmldir):
        os.mkdir(htmldir)
    p = plot(pt_lbe[0], pt_lbe[1], api_key, temp_html, map_width, map_height, temp_html, 32, 'hybrid')
    flagid = -1
    for flag in flags:
        if flag[0][16] != flagid and flagid != -1:
            continue
        lats = []
        lons = []
        color_index = flag[0][16] % 4000
        fillcolor = color_table[color_index]
        for row in flag:
            lat = row[11]
            lon = row[12]
            lats.append(lat)
            lons.append(lon)
        data = dict(lat=lats, lon=lons)
        source = ColumnDataSource(data=data)
        center = p.circle('lon', 'lat', size=4, alpha=0.2, color=fillcolor, source=source)
        a=1
    show(p)
    output_file(temp_html)