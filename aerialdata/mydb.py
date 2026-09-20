import cv2
import io
import os
import csv
import sqlite3
import math
import pandas as pd
from os.path import exists
import numpy as np
from PIL import Image
from datetime import datetime
import json
import mydb
from PIL import ImageDraw, ImageFont
from os import path
from random import randint
import random
import time
map_angle = 0
pixel_width = 0
EARTH_REDIUS = 6371.393
window_version = 0
linux_version = 1
_version = linux_version
_draw_mode_video = 0
_draw_mode_aerial = 1



def create_table(tablename, cur, conn):
    sql = "CREATE TABLE `%s` (`id` INTEGER,  `classid` INTEGER,  `left`	INTEGER, `top`	INTEGER, `right`	INTEGER, `bottom`	INTEGER, `aer_left`	INTEGER,\
        `aer_top`	INTEGER, `aer_right`	INTEGER, `aer_bottom`	INTEGER, `lat_lt`	REAL, `lon_lt`	REAL, `lat_rb`	REAL, `lon_rb`	REAL, `mean`	INTEGER, \
        `aera`	INTEGER, `flag`	INTEGER, `direction`	TEXT );" %tablename
    cur.execute(sql)
    conn.commit()

def create_aerialdata_table(tablename, cur, conn):
    sql = 'CREATE TABLE IF NOT EXISTS "%s" ("x" INTEGER, "y" INTEGER, "lat" REAL, "lon" REAL, "image_x" INTEGER, "image_y" INTEGER);' % tablename
    cur.execute(sql)
    conn.commit()

def insertdb_source(tablename, rows, cur, conn):
    count = 0
    for row in rows:
        id = row[0]
        classid = row[1]
        left = row[2]
        top = row[3]
        right = row[4]
        bottom = row[5]
        aer_left = row[6]
        aer_top = row[7]
        aer_right = row[8]
        aer_bottom = row[9]
        lat_lt = row[10]
        lon_lt = row[11]
        lat_rb  = row[12]
        lon_rb = row[13]
        mean = row[14]
        aera = row[15]
        flag = row[16]
        direction = row[17]
        s = "(%d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %f, %f, %f, %f, %d, %d, %d, '%s')" % (id, classid, \
                                                                              left, top, right, bottom, aer_left,
                                                                              aer_top, aer_right, aer_bottom, lat_lt,
                                                                              lon_lt, \
                                                                              lat_rb, lon_rb, mean, aera, flag, direction)
        sql = "insert into %s (id, classid, left, top, right, bottom, aer_left, \
        aer_top, aer_right, aer_bottom, lat_lt, lon_lt, lat_rb, lon_rb, mean, aera, flag, direction) values" % tablename
        sql = sql + s
        cur.execute(sql)
        count = count + 1
        if count > 1000:
            conn.commit()
            count = 0

def insertdb_carlist(tablename, cars, cur, conn):
    count = 0
    for car in cars:
        for r in car:
            row = tuple(r)
            id = row[0]
            classid = row[1]
            left = row[2]
            top = row[3]
            right = row[4]
            bottom = row[5]
            aer_left = row[6]
            aer_top = row[7]
            aer_right = row[8]
            aer_bottom = row[9]
            lat_lt = row[10]
            lon_lt = row[11]
            lat_rb  = row[12]
            lon_rb = row[13]
            mean = row[14]
            aera = row[15]
            flag = row[16]
            direction = row[17]
            s = "(%d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %f, %f, %f, %f, %d, %d, %d, '%s')" % (id, classid, \
                                                                                  left, top, right, bottom, aer_left,
                                                                                  aer_top, aer_right, aer_bottom, lat_lt,
                                                                                  lon_lt, \
                                                                                  lat_rb, lon_rb, mean, aera, flag, direction)
            sql = "insert into %s (id, classid, left, top, right, bottom, aer_left, \
            aer_top, aer_right, aer_bottom, lat_lt, lon_lt, lat_rb, lon_rb, mean, aera, flag, direction) values" % tablename
            sql = sql + s
            cur.execute(sql)
            count = count + 1
            if count > 1000:
                conn.commit()
                count = 0

def cal_distance(p1, p2):
    return math.sqrt(math.pow((p2[0] - p1[0]), 2) + math.pow((p2[1] - p1[1]), 2))

def copy_table(src_table, new_table, condition, binit, cur, conn):
    sql = "delete from %s" % new_table
    cur.execute(sql)
    conn.commit()
    sql =" select * from %s %s" % (src_table, condition)
    cur.execute(sql)
    rows = cur.fetchall()
    for row in rows:
        id = row[0]
        classid = row[1]
        left = row[2]
        top = row[3]
        right = row[4]
        bottom = row[5]
        aer_left = row[6]
        aer_top = row[7]
        aer_right = row[8]
        aer_bottom = row[9]
        lat_lt = row[10]
        lon_lt = row[11]
        lat_rb = row[12]
        lon_rb = row[13]
        mean = row[14]
        aera = row[15]
        flag = row[16]
        direction = row[17]
        if binit:
            flag = -1
        s = "(%d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %f, %f, %f, %f, %d, %d, %d, '%s')" % (id, classid, \
                                                                              left, top, right, bottom, aer_left,
                                                                              aer_top, aer_right, aer_bottom, lat_lt,
                                                                              lon_lt, \
                                                                              lat_rb, lon_rb, mean, aera, flag, direction)
        sql = "insert into %s (id, classid, left, top, right, bottom, aer_left, \
        aer_top, aer_right, aer_bottom, lat_lt, lon_lt, lat_rb, lon_rb, mean, aera, flag, direction) values" % new_table
        sql = sql + s
        cur.execute(sql)

    conn.commit()

def is_same_obj(row, obj):
    if row[0] != obj[0]:
        return False
    # if row[1] != obj[1]:
    #     return False
    if row[2] != obj[2]:
        return False
    if row[3] != obj[3]:
        return False
    if row[4] != obj[4]:
        return False
    if row[5] != obj[5]:
        return False
    if row[6] != obj[6]:
        return False
    if row[7] != obj[7]:
        return False
    if row[8] != obj[8]:
        return False
    if row[9] != obj[9]:
        return False
    return True

def is_like_obj_video(obj1, obj2):
    hr1 = True
    hr2 = True
    if obj1[0] != obj2[0]:
        hr1 = False
    obj1_lt = (obj1[2], obj1[3])
    obj2_lt = (obj2[2], obj2[3])
    max_distance = 50
    distance = cal_distance(obj1_lt, obj2_lt)
    if distance > max_distance:
        hr2 = False
    if hr1 and hr2:
        return True
    else:
        return False

def aera_rectangle(aer_left, aer_top, aer_right, aer_bottom):
    w = abs(aer_right - aer_left)
    h = abs(aer_bottom - aer_top)
    return w * h

def is_same_box(b, b1):
    hr = False
    a = aera_rectangle(b[0],b[1],b[2], b[3])
    a1 = aera_rectangle(b1[0],b1[1],b1[2], b1[3])
    scale = float(a) / float(a1)
    if scale > 0.9:
        hr = True
    else:
        hr = False
    return hr

def run_sql(sql, cur, conn , bcommit):
    cur.execute(sql)
    if bcommit:
        conn.commit()

def coord_str_list(coord_str, data_type):
    a = coord_str.split(',')
    x1 = float(a[0])
    y1 = float(a[1])
    pt = (x1, y1)
    if data_type == 'int':
        pt = (int(x1), int(y1))
    return pt


def get_aer_points(tablename, target_table, cur, conn):
    sql = "delete from %s" % target_table
    cur.execute(sql)
    conn.commit()
    aer_top = 0
    aer_left = 0
    aer_right = 0
    aer_bottom = 0
    lat_lt = 0.0
    lon_lt = 0.0
    lat_rb = 0.0
    lon_rb = 0.0
    mean = 0
    aera = 0
    direction = ""
    sql = "select * from %s order by id" % tablename
    cur.execute(sql)
    cars = cur.fetchall()
    for car in cars:
        print("current:", cars.index(car), "total:", len(cars))
        frameid = car[0]
        classid = car[1]
        left = car[2]
        top = car[3]
        right = car[4]
        bottom = car[5]
        mean = car[14]
        aera = car[15]
        flag = car[16]
        direction = car[17]
        sql = "select * from aerialdata where image_x = %d and image_y = %d" % (left, top)
        cur.execute(sql)
        data = cur.fetchone()
        if data != None:
            aer_left = data[0]
            aer_top = data[1]
            lat_lt = data[2]
            lon_lt = data[3]
        else:
            pass
        sql = "select * from aerialdata where image_x = %d and image_y = %d" % (right, bottom)
        cur.execute(sql)
        data = cur.fetchone()
        if data != None:
            aer_right = data[0]
            aer_bottom = data[1]
            lat_rb = data[2]
            lon_rb = data[3]
        else:
            pass
        sql = "insert into %s  values (%d, %d, %d, %d, %d, %d, %d, %d, %d, %d, %f, %f, %f, %f, %d, %d, %d, '%s')" \
              % (target_table, frameid, classid, left, top, right, bottom, aer_left, \
            aer_top, aer_right, aer_bottom, lat_lt, lon_lt, lat_rb, lon_rb, mean, aera, flag, direction)
        # sql = "insert into %s (id, classid, left, top, right, bottom, flag) values (%d, %d, %d, %d, %d, %d, %d)" % (
        # tablename, frameid, 3, left, top, right, bottom, flag)
        run_sql(sql, cur, conn, False)
    conn.commit()
def is_static(tablename, target_table, road_info_meter, road_info_pixel, pixel_info, direction, cur, conn):
    sql = "delete from %s" % target_table
    cur.execute(sql)
    conn.commit()
    sql = "select max(flag) from %s" % tablename
    cur.execute(sql)
    max_flag = cur.fetchone()[0]
    min_frames = 50
    min_distance = 100
    is_static = False
    is_short = False
    direction= "upward"
    for i in range(1, max_flag+ 1):
        sql = "select count(*) from %s where flag = %d" % (tablename, i)
        cur.execute(sql)
        cs = cur.fetchall()[0][0]
        print(i, cs)
        if cs == 0:
            continue
        sql = "select max(aer_top), min(aer_top) from %s where flag = %d order by id" % (tablename, i)
        cur.execute(sql)
        ys = cur.fetchall()
        if ys == None:
            continue
        max_top = ys[0][0]
        min_top = ys[0][1]
        distance_pixel = abs(max_top - min_top)
        distance_meter = distance_pixel * pixel_info[1] * 0.01
        # set direct type to 'static' if the displacement is less then 10 meter
        if distance_pixel < min_distance or cs < min_frames:
            if cs < min_frames:
                direction = "short"
            direction = "static"
        sql = "select * from %s where flag = %d" % (tablename, i)
        cur.execute(sql)
        rows = cur.fetchall()
        labeling.insertdb_onecar_change_direction(target_table, rows, direction, cur, conn)
        conn.commit()

def exportsql(outsql, conn):
    strcmd = "rm %s" % outsql
    if _version == window_version:
        strcmd = "del %s" % outsql
    if exists(outsql):
        os.remove(outsql)
    with io.open(outsql, 'w') as p:
        for line in conn.iterdump():
            p.write('%s\n' % line)

def exportdb(out_sql, dbname, conn):
    strcmd = "rm %s" % dbname
    if _version == window_version:
        strcmd = "del %s" % dbname
    start = datetime.now()
    exportsql(out_sql, conn)
    f = open(out_sql, "r")
    s = f.read()
    s1 = s.replace('CREATE TABLE "aerialdata"', 'CREATE TABLE IF NOT EXISTS "aerialdata"')
    s2 = s1.replace('CREATE TABLE "aerialdata1"', 'CREATE TABLE IF NOT EXISTS "aerialdata1"')
    s3 = s2.replace('CREATE TABLE "Frames"', 'CREATE TABLE IF NOT EXISTS "Frames"')
    s4 = s3.replace('CREATE TABLE "FramesAerial"', 'CREATE TABLE IF NOT EXISTS "FramesAerial"')
    s5 = s4.replace('CREATE TABLE "classtype"', 'CREATE TABLE IF NOT EXISTS "classtype"')
    s6 = s5.replace('CREATE TABLE "program_info_linux"', 'CREATE TABLE IF NOT EXISTS "program_info_linux"')
    f.close()
    if exists(dbname):
        os.remove(dbname)
    conn1 = sqlite3.connect(dbname)
    cur1 = conn1.cursor()
    cur1.executescript(s6)
    conn1.close()

def export_sql_from_db(dbname, out_sql):
    conn = sqlite3.connect(dbname)
    exportsql(out_sql, conn)

def create_memorydb_from_sqlfile(sqlname):
    dbname = ":memory:"
    f = open(sqlname, "r")
    s = f.read()
    f.close()
    conn = sqlite3.connect(dbname)
    cur = conn.cursor()
    cur.executescript(s)
    return conn

def create_empty_memorydb():
    dbname = ":memory:"
    conn = sqlite3.connect(dbname)
    return conn

def check_rect_boundary(value, pt):
    if value < pt[0]:
        value = pt[0]
    if value > pt[1]:
        value = pt[1]
    return value

def find_elements(in_list, sources):
    out_list = []

    for i in in_list:
        for r in sources:
            if i[0] == r[0] and i[1] == r[1]:
                out_list.append(r)
                break
    return out_list

def get_neighbor(ct, boundary, rows, step):
    rt = []
    ct_x = ct[0]
    ct_y = ct[1]
    range_x = (boundary[0], boundary[2])
    range_y = (boundary[1], boundary[3])
    #left
    for i in range(step):
        x = ct_x - i -1
        ins = []
        outs = []
        x = check_rect_boundary(x, range_x)
        for j in range(step):
            y = check_rect_boundary(ct_y, range_y)
            y1 = check_rect_boundary(ct_y - step, range_y)
            y2 = check_rect_boundary(ct_y + step, range_y)
        ins.append((x, y))
        ins.append((x, y1))
        ins.append((x, y2))
        outs = find_elements(ins, rows)
        rt.append(outs)

    return rt

def find_near_data(current, totals, center_index, rect):
    step = 1
    center = (current[0], current[1])
    neighbor = []
    while 1:
        ls = []
        ts = []
        rs = []
        bs = []
        neighbor = get_neighbor(center, rect, totals, step)
        if len(neighbor) == 0:
            step = step + 1
            neighbor = get_neighbor(center, rect, step)
        else:
            break

def export_csv(tablename, csvfile, condition, cur, conn):
    sql = "select * from %s %s" % (tablename, condition)
    #print(sql)
    clients = pd.read_sql(sql, conn)
    clients.to_csv(csvfile, index=False)
    # cur.execute(sql)
    # with open(csvfile, 'w', newline='') as csv_file:
    #     csv_writer = csv.writer(csv_file)
    #     csv_writer.writerow([i[0] for i in cur.description])
    #     csv_writer.writerows(cur)

def import_csv(tablename, csvfile, cur, conn):
    datas = pd.read_csv(csvfile)
    datas.to_sql(tablename, conn, if_exists='append', index = False)

def frames2db1(jsonfile, frameid, cur, conn):
    fp = open(jsonfile)
    j = json.load(fp)
    for i in j:
        # frameid = i['image_id']
        classid = i['category_id']
        boxes = i['bbox']
        left = boxes[0]
        top = boxes[1]
        width = boxes[2]
        height = boxes[3]
        confidence = i['score']
        sql = "insert into Frames values (%d, %d, %f, %f, %f, %f, %f)" % (frameid, classid, left, top, width, height, confidence)
        cur.execute(sql)
        if frameid > 1000:
            conn.commit()
    fp.close()
    conn.commit()

def frames2db(jsonfile, threadhold, cur, conn):
    fp = open(jsonfile)
    j = json.load(fp)
    for i in j:
        frameid = i['image_id']
        classid = i['category_id']
        hr = classid >=1 and classid <=8
        if not hr:
            continue
        boxes = i['bbox']
        left = boxes[0]
        top = boxes[1]
        width = boxes[2]
        height = boxes[3]
        confidence = i['score']
        int_conf = float(confidence)
        if int_conf < threadhold:
            continue
        sql = "insert into Frames values (%d, %d, %f, %f, %f, %f, %f)" % (frameid, classid, left, top, width, height, confidence)
        cur.execute(sql)
        if frameid > 800:
            conn.commit()
    fp.close()
    conn.commit()

def record_to_frames1(rows):
    frameid = 0
    frames = []
    frame = []
    index = 0
    for s in rows:
        row = list(s)
        if row[0] != frameid:
            frameid = frameid + 1
            frames.append(frame)
            frame = []
            frame.append(row)
        else:
            frame.append(row)
    frames.append(frame)
    return frames

def record_to_flags(src_table, cur, conn):
    sql = "select count(*) from %s" %src_table
    cur.execute(sql)
    record_size = cur.fetchone()[0]
    sql = "select max(flag) from %s" %src_table
    cur.execute(sql)
    flag_size = cur.fetchone()[0]
    total_record = 0
    flags = []
    for i in range(-1, flag_size + 1):
        sql = "select * from %s where flag=%d order by id"% (src_table, i)
        cur.execute(sql)
        flag = cur.fetchall()
        sizes = len(flag)
        if len(flag) == 0:
            continue
        for obj in flag:
            x = flag.index(obj)
            flag[x] = list(obj)
        flags.append(list(flag))
        total_record = total_record + len(flag)
        if total_record >= record_size:
            break
    return flags

def record_to_frames(src_table, cur, conn):
    sql = "select * from %s order by id" %src_table
    cur.execute(sql)
    template_obj = list(cur.fetchall()[0])

    sql = "select count(*) from %s" %src_table
    cur.execute(sql)
    record_size = cur.fetchone()[0]
    sql = "select max(id) from %s" %src_table
    cur.execute(sql)
    frame_size = cur.fetchone()[0]
    total_record = 0
    empty_obj = []
    if src_table == "Frames":
        max_row = 7
    else:
        max_row = 18
    for i in range(max_row):
        empty_obj.append(-1)
    frames = []
    # template_obj = create_empty_obj(tablename, cur, conn)
    bFirst = True
    for i in range(frame_size + 1):
        frame= []
        if src_table.lower() == "frames":
            sql = "select * from %s where id=%d order by id, top DESC, left DESC" % (src_table, i)
        else:
            sql = "select * from %s where id=%d order by id DESC,top DESC, left DESC"% (src_table, i)
        cur.execute(sql)
        frame = cur.fetchall()
        sizes = len(frame)
        if len(frame) == 0:
            a= template_obj.copy()
            a[0] = i
            a[1] = -1
            frame.append(a)
            frames.append(frame)
            continue
        frames.append(frame)
        # total_record = total_record + len(frame)
        # if total_record >= record_size:
        #     break
    return frames

def framesAerial2Objaerial(cur, conn):
    sql = "delete from objInAerial"
    cur.execute(sql)
    conn.commit()
    sql = "select * from frames order by id"
    cur.execute(sql)
    sources = cur.fetchall()
    for i in sources:
        print("current/total", i[0], len(sources))
        id = i[0]
        classid= i[1]
        left = i[2]
        top = i[3]
        width = int(i[4])
        height = int(i[5])
        confidence = i[6]
        ct_x = int(left + width * 0.5)
        ct_y = int(top + height * 0.5)
        sql = "select x,y,lat,lon from aerialdata where image_x=%d and image_y=%d" %(ct_x, ct_y)
        cur.execute(sql)
        d = cur.fetchone()
        if d == None:
            aer_x = 0
            aer_y = 0
            lat_ct = 0.0
            lon_ct = 0.0
        else:
            aer_x = d[0]
            aer_y = d[1]
            lat_ct = d[2]
            lon_ct = d[3]

        aera = width * height
        mean = 0
        sqrtt = 0.0
        flag = -1
        direction = ""
        sql = "insert into objInAerial values (%d,%d,%d,%d,%d,%d,%f,%d,%d,%d,%d,%f,%f,%d,%f,%f,%d, '%s')" % (
        id, classid, left, top, width, height, confidence, ct_x, ct_y, aer_x, aer_y, lat_ct, lon_ct, aera, mean, sqrtt, flag, direction)
        cur.execute(sql)
    conn.commit()

