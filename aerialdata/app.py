import math
import shutil
from os.path import exists
import json
#from mpi4py import MPI
import mydb
import math
import sqlite3
import myclass
import myearth as er
import os
# from mpi4py import MPI
from datetime import datetime
import sys,getopt
import mydraw
from PIL import Image
from PIL import ImageDraw, ImageFont
if __name__ == '__main__':

    data = list(sys.argv[1:])
    root_path = myclass.add_slash(data[1])
    casename = data[3]
    home_path = root_path + casename + "/"
    dbname = home_path + "%s.db" %casename
    aerialmap = home_path + "aerialmap.jpg"
    #get case info
    conn = sqlite3.connect(dbname)
    cur = conn.cursor()
    # step 0: read system info
    sql = "select * from  program_info_linux"
    cur.execute(sql)
    data = cur.fetchone()
    lte = data[0]
    rte = data[1]
    lbe = data[2]
    rbe = data[3]
    lt = data[4]
    rt = data[5]
    lb = data[6]
    rb = data[7]
    aerial_background = home_path + data[8]
    video_background = home_path + data[9]
    out_path_video = home_path + data[10]
    out_path_aerial = home_path + data[11]
    input_path = home_path + data[12]
    fontname = root_path + data[13]
    video_path = root_path + data[14]
    src_image_path = home_path + data[15]
    azimuth  = data[17]
    geodesic = data[18]

    pt_lte = myclass.coord_str_list(lte, 'float')
    pt_rte = myclass.coord_str_list(rte, 'float')
    pt_lbe = myclass.coord_str_list(lbe, 'float')
    pt_rbe = myclass.coord_str_list(rbe, 'float')

    pt_lt = myclass.coord_str_list(lt, 'int')
    pt_rt = myclass.coord_str_list(rt, 'int')
    pt_lb = myclass.coord_str_list(lb, 'int')
    pt_rb = myclass.coord_str_list(rb, 'int')

    road_top_width_meter = er.cal_earth_distance(pt_lte, pt_rte)
    road_left_height_meter = er.cal_earth_distance(pt_lte, pt_lbe)
    road_bottom_width_meter = er.cal_earth_distance(pt_lbe, pt_rbe)
    road_right_height_meter = er.cal_earth_distance(pt_rte, pt_rbe)

    road_left_width_pixel = er.cal_distance(pt_lt, pt_rt)
    road_top_height_pixel = er.cal_distance(pt_lt, pt_lb)
    road_right_width_pixel = er.cal_distance(pt_lb, pt_rb)
    road_bottom_height_pixel = er.cal_distance(pt_rt, pt_rb)

    pixel_width_cenimeter  = road_top_width_meter * 100 / road_left_width_pixel
    pixel_height_cenimeter = road_right_height_meter * 100 / road_top_height_pixel
    road_info_meter = (road_top_width_meter, road_right_height_meter)
    road_info_pixel = (road_left_width_pixel, road_top_height_pixel)
    pixel_info = (pixel_width_cenimeter, pixel_height_cenimeter)
    road_left_angle = er.deg(er.cal_angle(pt_lt, pt_lb))
    road_right_angle = er.deg(er.cal_angle(pt_rt, pt_rb))
    road_top_angle = er.deg(er.cal_angle(pt_lt, pt_rt))
    road_bottom_angle = er.deg(er.cal_angle(pt_lb, pt_rb))

    # 產生空拍圖對照表
    # er.create_aerialmap(pt_lte, pt_rte, pt_lbe, pt_rbe, home_path, geodesic, cur, conn)
    # conn.close()

    # 空拍圖跟影像寬度的比例
    im = Image.open(aerial_background)
    aerial_width = im.width
    aerial_height = im.height

    color_table = myclass.create_random_color_table(4000)
    outdir = home_path + "/roadmap/"
    if not exists(outdir):
        os.mkdir(outdir)

    poly_road = [pt_lt, pt_rt, pt_rb, pt_lb]

    #原始大四邊形
    #邊緣直綫及綫上每一個點
    lefts = er.line_coordinates(pt_lt, pt_lb)
    tops = er.line_coordinates(pt_lt, pt_rt)
    rights = er.line_coordinates(pt_rt, pt_rb)
    bottoms = er.line_coordinates(pt_lb, pt_rb)
    #tops， bottoms 的斜率
    slope_top = er.slopee(pt_lt, pt_rt)
    slope_bottom = er.slopee(pt_lb, pt_rb)
    slope_left = er.slopee(pt_lb, pt_lt)
    slope_right = er.slopee(pt_rt, pt_rb)
    # 不規則四邊形的質量中心
    centroid = er.centroid(pt_lt, pt_rt, pt_rb, pt_lb)
    # 不規則四邊形的幾何中心
    geo_center = er.geo_center(pt_lt, pt_rt, pt_rb, pt_lb)
    print(len(lefts), len(tops), len(rights), len(bottoms), centroid, geo_center)
    whole_image = home_path + "whole.jpg"
    shapes = mydraw.drawlines(video_background, whole_image, lefts, tops, rights, bottoms, centroid, geo_center, 'blue', 'red')

    #計算l0
    # #計算最長邊的點跟tops的平行綫，及其每一點
    earth_json = home_path + "earthmap8.json"
    fp1 = open(earth_json, "r")
    s = fp1.read()
    d = json.loads(s)
    fp1.close()

    l0_lt = d["lt0"]
    l0_rt = d["rt0"]
    l0_rb = d["rb0"]
    l0_lb = d["lb0"]

    l0_lte = d["lte0"]
    l0_rte = d["rte0"]
    l0_rbe = d["rbe0"]
    l0_lbe = d["lbe0"]

    l1_lt = d["lt1"]
    l1_rt = d["rt1"]
    l1_rb = d["rb1"]
    l1_lb = d["lb1"]

    l1_lte = d["lte1"]
    l1_rte = d["rte1"]
    l1_rbe = d["rbe1"]
    l1_lbe = d["lbe1"]

    l2_lt = d["lt2"]
    l2_rt = d["rt2"]
    l2_rb = d["rb2"]
    l2_lb = d["lb2"]

    l2_lte = d["lte2"]
    l2_rte = d["rte2"]
    l2_rbe = d["rbe2"]
    l2_lbe = d["lbe2"]

    l3_lt = d["lt3"]
    l3_rt = d["rt3"]
    l3_rb = d["rb3"]
    l3_lb = d["lb3"]

    l3_lte = d["lte3"]
    l3_rte = d["rte3"]
    l3_rbe = d["rbe3"]
    l3_lbe = d["lbe3"]

    l0_poly = [pt_lt, pt_rt, l0_rb, l0_lb]
    l1_poly = [l0_poly[3], l0_poly[2], l1_rb, l1_lb]
    l2_poly = [l1_poly[3], l1_poly[2], l2_rb, l2_lb]
    l3_poly = [l2_lb, l2_rb, pt_rb, pt_lb]

    l0_earth = [l0_lte, l0_rte, l0_rbe, l0_lbe]
    l1_earth = [l1_lte, l1_rte, l1_rbe, l1_lbe]
    l2_earth = [l2_lte, l2_rte, l2_rbe, l2_lbe]
    l3_earth = [l3_lte, l3_rte, l3_rbe, l3_lbe]


    l0_centroid = er.rect_centroid(l0_poly)
    l0_geo = er.rect_geo_center(l0_poly)
    l0_lefts = er.line_coordinates(l0_poly[0], l0_poly[3])
    l0_tops = er.line_coordinates(l0_poly[0], l0_poly[1])
    l0_rights = er.line_coordinates(l0_poly[1], l0_poly[2])
    l0_bottoms = er.line_coordinates(l0_poly[3], l0_poly[2])

    l1_centroid = er.rect_centroid(l1_poly)
    l1_geo = er.rect_geo_center(l1_poly)
    l1_lefts = er.line_coordinates(l1_poly[0], l1_poly[3])
    l1_tops = er.line_coordinates(l1_poly[0], l1_poly[1])
    l1_rights = er.line_coordinates(l1_poly[1], l1_poly[2])
    l1_bottoms = er.line_coordinates(l1_poly[3], l1_poly[2])

    l2_centroid = er.rect_centroid(l2_poly)
    l2_geo = er.rect_geo_center(l2_poly)
    l2_lefts = er.line_coordinates(l2_poly[0], l2_poly[3])
    l2_tops = er.line_coordinates(l2_poly[0], l2_poly[1])
    l2_rights = er.line_coordinates(l2_poly[1], l2_poly[2])
    l2_bottoms = er.line_coordinates(l2_poly[3], l2_poly[2])

    l3_centroid = er.rect_centroid(l3_poly)
    l3_geo = er.rect_geo_center(l3_poly)
    l3_lefts = er.line_coordinates(l3_poly[0], l3_poly[3])
    l3_tops = er.line_coordinates(l3_poly[0], l3_poly[1])
    l3_rights = er.line_coordinates(l3_poly[1], l3_poly[2])
    l3_bottoms = er.line_coordinates(l3_poly[3], l3_poly[2])

    block_image = home_path + "l0.jpg"
    mydraw.drawlines(video_background, block_image, l0_lefts, l0_tops, l0_rights, l0_bottoms, 0, 0, 'yellow', 'yellow')
    mydraw.drawlines(whole_image, whole_image, l0_lefts, l0_tops, l0_rights, l0_bottoms, 0, 0, 'yellow', 'yellow')

    block_image = home_path + "l1.jpg"
    mydraw.drawlines(video_background, block_image, l1_lefts, l1_tops, l1_rights, l1_bottoms, 0, 0, 'green', 'green')
    mydraw.drawlines(whole_image, whole_image, l1_lefts, l1_tops, l1_rights, l1_bottoms, 0, 0, 'green', 'green')

    block_image = home_path + "l2.jpg"
    mydraw.drawlines(video_background, block_image, l2_lefts, l2_tops, l2_rights, l2_bottoms, 0, 0, 'white', 'white')
    mydraw.drawlines(whole_image, whole_image, l2_lefts, l2_tops, l2_rights, l2_bottoms, 0, 0, 'white', 'white')

    block_image = home_path + "l3.jpg"
    mydraw.drawlines(video_background, block_image, l3_lefts, l3_tops, l3_rights, l3_bottoms, 0, 0, 'red', 'red')
    mydraw.drawlines(whole_image, whole_image, l3_lefts, l3_tops, l3_rights, l3_bottoms, 0, 0, 'red', 'red')

    #各路段的斜率
    l0_slope_top = er.slopee(l0_poly[0], l0_poly[1])
    l0_slope_bottom = er.slopee(l0_poly[3], l0_poly[2])

    l1_slope_top = er.slopee(l1_poly[0], l1_poly[1])
    l1_slope_bottom = er.slopee(l1_poly[3], l1_poly[2])

    l2_slope_top = er.slopee(l2_poly[0], l2_poly[1])
    l2_slope_bottom = er.slopee(l2_poly[3], l2_poly[2])

    l3_slope_top = er.slopee(l3_poly[0], l3_poly[1])
    l3_slope_bottom = er.slopee(l3_poly[3], l3_poly[2])

    #存到資料庫
    sql = "delete from aerialdata1"
    cur.execute(sql)
    conn.commit()

    #
    verts=[]
    l0_aerial_height=0
    l0_heights_cm = 0
    scale_pixel = 0
    aerial_step = 0
    l0_top_width = er.cal_earth_distance(l0_lte, l0_rte) * 100   #轉換成公分
    l0_bottom_width = er.cal_earth_distance(l0_lbe, l0_rbe) * 100
    l0_left_height = er.cal_earth_distance(l0_lte, l0_lbe) * 100
    l0_right_height = er.cal_earth_distance(l0_rte, l0_rbe)* 100

    l1_top_width = er.cal_earth_distance(l1_lte, l1_rte) * 100  # 轉換成公分
    l1_bottom_width = er.cal_earth_distance(l1_lbe, l1_rbe) * 100
    l1_left_height = er.cal_earth_distance(l1_lte, l1_lbe) * 100
    l1_right_height = er.cal_earth_distance(l1_rte, l1_rbe) * 100

    l2_top_width = er.cal_earth_distance(l2_lte, l2_rte) * 100   #轉換成公分
    l2_bottom_width = er.cal_earth_distance(l2_lbe, l2_rbe) * 100
    l2_left_height = er.cal_earth_distance(l2_lte, l2_lbe) * 100
    l2_right_height = er.cal_earth_distance(l2_rte, l2_rbe)* 100

    l3_top_width = er.cal_earth_distance(l3_lte, l3_rte) * 100   #轉換成公分
    l3_bottom_width = er.cal_earth_distance(l3_lbe, l3_rbe) * 100
    l3_left_height = er.cal_earth_distance(l3_lte, l3_lbe) * 100
    l3_right_height = er.cal_earth_distance(l3_rte, l3_rbe)* 100

    #l0
    outline_image = home_path + "l0.jpg"
    lines_direction= 0     #0:left, 1:right
    if len(l0_lefts) >= len(l0_rights):
        #找影像走了幾點， 對應到空拍圖走了多少距離， 找出經緯度， 產生新的空拍圖
        verts = l0_lefts
        lines_direction = 0
        vert_heihgt = l0_left_height
        pixel_height = vert_heihgt / len(verts) #每一個點的長度
        aerial_step = pixel_height * 0.333 #在aerialdata走的格數， 3公分一格
        l0_aerial_bottom = myclass.round_int(len(verts) * aerial_step)
        sql = "select * from aerialdata where x=0 and y=%d" % l0_aerial_bottom
        cur.execute(sql)
        l0_bottom_lat = cur.fetchone()
    else:
        verts = l0_rights
        lines_direction = 1
        vert_heihgt = l0_right_height
        pixel_height = vert_heihgt / len(verts)  # 每一個點的長度
        aerial_step = pixel_height * 0.333  # 在aerialdata走的格數， 3公分一格
        l0_aerial_bottom = myclass.round_int(len(verts) * aerial_step)
        sql = "select * from aerialdata where x=0 and y=%d" % l0_aerial_bottom
        cur.execute(sql)
        l0_bottom_lat = cur.fetchone()
    #
    # #x分量比例
    c_top = l0_top_width / len(l0_tops)
    a = l0_tops[0]
    a1 = l0_tops[1]
    x= er.cal_distance(a, a1)
    #k_top 為影像上tops的每一點x分量走在空拍圖的x距離
    k_top = x*c_top
    #
    c_bottom = l0_bottom_width / len(l0_bottoms)
    b = l0_bottoms[0]
    b1 = l0_bottoms[1]
    x1= er.cal_distance(b, b1)
    #k_bottom 為影像上bottoms的x分量每一點走在空拍圖的x距離
    k_bottom= x*c_bottom
    #
    # # 求下一點的平行綫
    line_index=1
    for i in range(len(verts)):
        # 求最長邊的下一點，跟bottom 的平行綫
        centroid = verts[i]
        angle_y = er.cal_angle(l0_poly[0], centroid)
        if angle_y == 0:
            angle_y=1
        inter_centroid = er.interception(slope_top, centroid)
        centroid_line = er.points_on_line(poly_road, slope_top, inter_centroid, 0, shapes[0])
        if i % 2 == 0:
            line_color = 'red'
        else:
            line_color = 'blue'
        mydraw.drawline(outline_image, outline_image, centroid_line, line_color)
        distance_pixel = er.cal_distance(l0_poly[0], centroid)
        c = aerial_width / len(centroid_line)
        a = centroid_line[0]
        a1 = centroid_line[1]
        x = er.cal_distance(a, a1)
        angle_x = er.cal_angle(a, a1)
        if angle_x <=0:
            angle_x=1
        k = x * c
        aer_x = 0
        #計算aer_y 要走幾格
        #每一點的間隔， 公分

        h1 = er.cal_distance(l0_poly[3], centroid)
        if h1 == 0:
            h1 = 1
        #一點3公分， 除以3就等於格數
        scale = h1*0.3333* angle_x
        aer_y = int(l0_aerial_bottom - (aerial_step * i))
        for pt in centroid_line:
            image_x = myclass.round_int(pt[0])
            image_y = myclass.round_int(pt[1])
            aer_x = myclass.round_int(centroid_line.index(pt) * k)
            if aer_x > aerial_width - 1:
                break
            #y分量

            sql = "select * from aerialdata where x=%d and y=%d" % (aer_x, aer_y)
            cur.execute(sql)
            rows = cur.fetchall()

            if len(rows) == 0:
                aa = 1
                continue
            row = rows[0]
            lat = row[2]
            lon = row[3]
            sql = "insert into aerialdata1 values(%d,%d,%lf,%lf,%d,%d)" % (aer_x, aer_y, lat, lon, image_x, image_y)
            cur.execute(sql)
            print(sql)
        line_index = line_index + 1
        conn.commit()


    # 計算l1
    outline_image = home_path + "l1.jpg"
    verts=[]
    l0_aerial_height=0
    l0_heights_cm = 0
    scale_pixel = 0
    aerial_step = 0
    #y分量
    if lines_direction == 0:
        #找影像走了幾點， 對應到空拍圖走了多少距離， 找出經緯度， 產生新的空拍圖
        verts = l1_lefts
        vert_heihgt = l1_left_height
        pixel_height = vert_heihgt / len(verts) #每一個點的長度
        aerial_step = pixel_height * 0.333 #在aerialdata走的格數， 3公分一格
        l1_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l0_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l1_aerial_bottom
        cur.execute(sql)
        l1_bottom_lat = cur.fetchone()

    else:
        verts = l1_rights
        vert_heihgt = l1_right_height
        pixel_height = vert_heihgt / len(verts)  # 每一個點的長度
        aerial_step = pixel_height * 0.333  # 在aerialdata走的格數， 3公分一格
        l1_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l0_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l1_aerial_bottom
        cur.execute(sql)
        l1_bottom_lat = cur.fetchone()

    #x分量比例
    c_top = l1_top_width / len(l1_tops)
    a = l1_tops[0]
    a1 = l1_tops[1]
    x= er.cal_distance(a, a1)
    #k_top 為影像上tops的每一點x分量走在空拍圖的x距離
    k_top = x*c_top

    c_bottom = l1_bottom_width / len(l1_bottoms)
    b = l1_bottoms[0]
    b1 = l1_bottoms[1]
    x1= er.cal_distance(b, b1)
    #k_bottom 為影像上bottoms的x分量每一點走在空拍圖的x距離
    k_bottom= x*c_bottom

    # 求下一點的平行綫
    line_index=1

    for i in range(len(verts)):
        # 求最長邊的下一點，跟bottom 的平行綫
        centroid = verts[i]
        cent = centroid
        angle_y = er.cal_angle(l1_poly[0], centroid)
        if angle_y == 0:
            angle_y=1
        inter_centroid = er.interception(slope_top, centroid)
        centroid_line = er.points_on_line(poly_road, slope_top, inter_centroid, 0, shapes[0])
        if i % 2 == 0:
            line_color = 'green'
        else:
            line_color = 'green'
        mydraw.drawline(outline_image, outline_image, centroid_line, line_color)
        distance_pixel = er.cal_distance(l0_poly[0], centroid)
        c = aerial_width / len(centroid_line)
        a = centroid_line[0]
        a1 = centroid_line[1]
        x = er.cal_distance(a, a1)
        angle_x = er.cal_angle(a, a1)
        if angle_x <=0:
            angle_x=1
        k = x * c
        aer_x = 0
        #計算aer_y 要走幾格
        #每一點的間隔， 公分

        h1 = er.cal_distance(l1_poly[3], centroid)
        if h1 == 0:
            h1 = 1
        #一點3公分， 除以3就等於格數
        scale = h1*0.3333* angle_x
        aer_y = int(l1_aerial_bottom - (aerial_step * i))
        for pt in centroid_line:
            image_x = myclass.round_int(pt[0])
            image_y = myclass.round_int(pt[1])
            aer_x = myclass.round_int(centroid_line.index(pt) * k)
            if aer_x > aerial_width - 1:
                break
            #y分量

            sql = "select * from aerialdata where x=%d and y=%d" % (aer_x, aer_y)
            cur.execute(sql)
            rows = cur.fetchall()

            if len(rows) == 0:
                aa = 1
                continue
            row = rows[0]
            lat = row[2]
            lon = row[3]
            sql = "insert into aerialdata1 values(%d,%d,%lf,%lf,%d,%d)" % (aer_x, aer_y, lat, lon, image_x, image_y)
            cur.execute(sql)
            print(sql)
        line_index = line_index + 1
        conn.commit()


    #l2
    outline_image = home_path + "l2.jpg"
    verts=[]
    l2_aerial_height=0
    l2_heights_cm = 0
    scale_pixel = 0
    aerial_step = 0
    #y分量
    if lines_direction == 0:
        #找影像走了幾點， 對應到空拍圖走了多少距離， 找出經緯度， 產生新的空拍圖
        verts = l2_lefts
        vert_heihgt = l2_left_height
        pixel_height = vert_heihgt / len(verts) #每一個點的長度
        aerial_step = pixel_height * 0.333 #在aerialdata走的格數， 3公分一格
        l2_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l1_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l2_aerial_bottom
        cur.execute(sql)
        l2_bottom_lat = cur.fetchone()

    else:
        verts = l2_rights
        vert_heihgt = l2_right_height
        pixel_height = vert_heihgt / len(verts)  # 每一個點的長度
        aerial_step = pixel_height * 0.333  # 在aerialdata走的格數， 3公分一格
        l2_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l1_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l2_aerial_bottom
        cur.execute(sql)
        l2_bottom_lat = cur.fetchone()

    #x分量比例
    c_top = l2_top_width / len(l2_tops)
    a = l2_tops[0]
    a1 = l2_tops[1]
    x= er.cal_distance(a, a1)
    #k_top 為影像上tops的每一點x分量走在空拍圖的x距離
    k_top = x*c_top

    c_bottom = l2_bottom_width / len(l2_bottoms)
    b = l2_bottoms[0]
    b1 = l2_bottoms[1]
    x1= er.cal_distance(b, b1)
    #k_bottom 為影像上bottoms的x分量每一點走在空拍圖的x距離
    k_bottom= x*c_bottom

    # 求下一點的平行綫
    line_index=1

    for i in range(len(verts)):
        # 求最長邊的下一點，跟bottom 的平行綫
        centroid = verts[i]
        cent = centroid
        angle_y = er.cal_angle(l2_poly[0], centroid)
        if angle_y == 0:
            angle_y=1
        inter_centroid = er.interception(slope_top, centroid)
        centroid_line = er.points_on_line(poly_road, slope_top, inter_centroid, 0, shapes[0])
        if i % 2 == 0:
            line_color = 'yellow'
        else:
            line_color = 'yellow'
        mydraw.drawline(outline_image, outline_image, centroid_line, line_color)
        distance_pixel = er.cal_distance(l2_poly[0], centroid)
        c = aerial_width / len(centroid_line)
        a = centroid_line[0]
        a1 = centroid_line[1]
        x = er.cal_distance(a, a1)
        angle_x = er.cal_angle(a, a1)
        if angle_x <=0:
            angle_x=1
        k = x * c
        aer_x = 0
        #計算aer_y 要走幾格
        #每一點的間隔， 公分

        h1 = er.cal_distance(l2_poly[3], centroid)
        if h1 == 0:
            h1 = 1
        #一點3公分， 除以3就等於格數
        scale = h1*0.3333* angle_x
        aer_y = int(l2_aerial_bottom - (aerial_step * i))
        for pt in centroid_line:
            image_x = myclass.round_int(pt[0])
            image_y = myclass.round_int(pt[1])
            aer_x = myclass.round_int(centroid_line.index(pt) * k)
            if aer_x > aerial_width - 1:
                break
            #y分量

            sql = "select * from aerialdata where x=%d and y=%d" % (aer_x, aer_y)
            cur.execute(sql)
            rows = cur.fetchall()

            if len(rows) == 0:
                aa = 1
                continue
            row = rows[0]
            lat = row[2]
            lon = row[3]
            sql = "insert into aerialdata1 values(%d,%d,%lf,%lf,%d,%d)" % (aer_x, aer_y, lat, lon, image_x, image_y)
            cur.execute(sql)
            print(sql)
        line_index = line_index + 1
        conn.commit()


    #l3
    outline_image = home_path + "l3.jpg"
    verts=[]
    l3_aerial_height=0
    l3_heights_cm = 0
    scale_pixel = 0
    aerial_step = 0
    #y分量
    if lines_direction == 0:
        #找影像走了幾點， 對應到空拍圖走了多少距離， 找出經緯度， 產生新的空拍圖
        verts = l3_lefts
        vert_heihgt = l3_left_height
        pixel_height = vert_heihgt / len(verts) #每一個點的長度
        aerial_step = pixel_height * 0.333 #在aerialdata走的格數， 3公分一格
        l3_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l2_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l3_aerial_bottom
        cur.execute(sql)
        l3_bottom_lat = cur.fetchone()

    else:
        verts = l3_rights
        vert_heihgt = l3_right_height
        pixel_height = vert_heihgt / len(verts)  # 每一個點的長度
        aerial_step = pixel_height * 0.333  # 在aerialdata走的格數， 3公分一格
        l3_aerial_bottom = myclass.round_int(len(verts) * aerial_step) + l2_aerial_bottom
        sql = "select * from aerialdata where x=0 and y=%d" % l3_aerial_bottom
        cur.execute(sql)
        l3_bottom_lat = cur.fetchone()

    #x分量比例
    c_top = l3_top_width / len(l3_tops)
    a = l3_tops[0]
    a1 = l3_tops[1]
    x= er.cal_distance(a, a1)
    #k_top 為影像上tops的每一點x分量走在空拍圖的x距離
    k_top = x*c_top

    c_bottom = l3_bottom_width / len(l3_bottoms)
    b = l3_bottoms[0]
    b1 = l3_bottoms[1]
    x1= er.cal_distance(b, b1)
    #k_bottom 為影像上bottoms的x分量每一點走在空拍圖的x距離
    k_bottom= x*c_bottom

    # 求下一點的平行綫
    line_index=1

    for i in range(len(verts)):
        # 求最長邊的下一點，跟bottom 的平行綫
        centroid = verts[i]
        cent = centroid
        angle_y = er.cal_angle(l3_poly[0], centroid)
        if angle_y == 0:
            angle_y=1
        inter_centroid = er.interception(slope_top, centroid)
        centroid_line = er.points_on_line(poly_road, slope_top, inter_centroid, 0, shapes[0])
        if i % 2 == 0:
            line_color = 'blue'
        else:
            line_color = 'blue'
        mydraw.drawline(outline_image, outline_image, centroid_line, line_color)
        distance_pixel = er.cal_distance(l3_poly[0], centroid)
        c = aerial_width / len(centroid_line)
        a = centroid_line[0]
        a1 = centroid_line[1]
        x = er.cal_distance(a, a1)
        angle_x = er.cal_angle(a, a1)
        if angle_x <=0:
            angle_x=1
        k = x * c
        aer_x = 0
        #計算aer_y 要走幾格
        #每一點的間隔， 公分

        h1 = er.cal_distance(l3_poly[3], centroid)
        if h1 == 0:
            h1 = 1
        #一點3公分， 除以3就等於格數
        scale = h1*0.3333* angle_x
        aer_y = int(l3_aerial_bottom - (aerial_step * i))
        for pt in centroid_line:
            image_x = myclass.round_int(pt[0])
            image_y = myclass.round_int(pt[1])
            aer_x = myclass.round_int(centroid_line.index(pt) * k)
            if aer_x > aerial_width - 1:
                break
            #y分量

            sql = "select * from aerialdata where x=%d and y=%d" % (aer_x, aer_y)
            cur.execute(sql)
            rows = cur.fetchall()

            if len(rows) == 0:
                aa = 1
                continue
            row = rows[0]
            lat = row[2]
            lon = row[3]
            sql = "insert into aerialdata1 values(%d,%d,%lf,%lf,%d,%d)" % (aer_x, aer_y, lat, lon, image_x, image_y)
            cur.execute(sql)
            print(sql)
        line_index = line_index + 1
        conn.commit()




    conn.commit()
    conn.close()
    sys.exit()



