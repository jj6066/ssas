import os
import cv2
import math
import numpy as np
import matplotlib.pyplot as plt
from PIL import Image
from PIL import ImageDraw, ImageFont
import math
import random
from datetime import datetime
# import googlemaps
import sqlite3
import myclass

from geographiclib.geodesic import Geodesic
from math import radians, sin, cos, sqrt, atan2
EARTH_REDIUS = 6371.393


#計算2個經緯度的方位角
def cal_azimuth(pt1, pt2):
    geod = Geodesic.WGS84
    azimuth = geod.Inverse(pt1[0], pt1[1], pt2[0], pt2[1])['azi1']
    return azimuth

#二條平行綫的距離
def distance_between_parallel_lines(m1, b1, m2, b2):
    numerator = abs(b2 - b1)
    denominator = math.sqrt(1 + (m1 - m2) ** 2)
    distance = numerator / denominator
    return distance



#不規則四邊形的幾何中心
def geo_center(lt, rt, rb,lb):
    # 初始化几何中心的坐标
    centroid_x = 0
    centroid_y = 0
    vertices = [lt, rt, rb, lb]
    # 计算对角线的交点坐标
    diagonal_1 = [(vertices[0][0] + vertices[2][0]) / 2, (vertices[0][1] + vertices[2][1]) / 2]
    diagonal_2 = [(vertices[1][0] + vertices[3][0]) / 2, (vertices[1][1] + vertices[3][1]) / 2]

    # 计算几何中心的坐标
    centroid_x = (diagonal_1[0] + diagonal_2[0]) / 2
    centroid_y = (diagonal_1[1] + diagonal_2[1]) / 2

    return (centroid_x, centroid_y)

def rect_geo_center(rect):
    # 初始化几何中心的坐标
    centroid_x = 0
    centroid_y = 0
    vertices = rect
    # 计算对角线的交点坐标
    diagonal_1 = [(vertices[0][0] + vertices[2][0]) / 2, (vertices[0][1] + vertices[2][1]) / 2]
    diagonal_2 = [(vertices[1][0] + vertices[3][0]) / 2, (vertices[1][1] + vertices[3][1]) / 2]

    # 计算几何中心的坐标
    centroid_x = (diagonal_1[0] + diagonal_2[0]) / 2
    centroid_y = (diagonal_1[1] + diagonal_2[1]) / 2

    return (centroid_x, centroid_y)

#不規則四邊形的質量中心
def centroid(lt, rt, rb,lb):
    # 初始化重心的坐标
    centroid_x = 0
    centroid_y = 0
    vertices= [lt, rt, rb, lb]
    # 计算不规则四边形的面积
    area = 0

    for i in range(len(vertices)):
        # 获取当前顶点和下一个顶点的坐标
        current_vertex = vertices[i]
        next_vertex = vertices[(i + 1) % len(vertices)]  # % len(vertices) 是为了处理最后一个顶点和第一个顶点相连的情况

        # 计算当前三角形的面积
        triangle_area = (current_vertex[0] * next_vertex[1] - next_vertex[0] * current_vertex[1])

        # 更新不规则四边形的总面积
        area += triangle_area

        # 根据当前三角形的面积和顶点坐标更新重心的坐标
        centroid_x += (current_vertex[0] + next_vertex[0]) * triangle_area
        centroid_y += (current_vertex[1] + next_vertex[1]) * triangle_area

    # 计算不规则四边形的面积
    area *= 0.5

    # 计算重心的坐标
    centroid_x /= (6 * area)
    centroid_y /= (6 * area)

    return (centroid_x, centroid_y)


def rect_centroid(rect):
    # 初始化重心的坐标
    centroid_x = 0
    centroid_y = 0
    vertices= rect
    # 计算不规则四边形的面积
    area = 0

    for i in range(len(vertices)):
        # 获取当前顶点和下一个顶点的坐标
        current_vertex = vertices[i]
        next_vertex = vertices[(i + 1) % len(vertices)]  # % len(vertices) 是为了处理最后一个顶点和第一个顶点相连的情况

        # 计算当前三角形的面积
        triangle_area = (current_vertex[0] * next_vertex[1] - next_vertex[0] * current_vertex[1])

        # 更新不规则四边形的总面积
        area += triangle_area

        # 根据当前三角形的面积和顶点坐标更新重心的坐标
        centroid_x += (current_vertex[0] + next_vertex[0]) * triangle_area
        centroid_y += (current_vertex[1] + next_vertex[1]) * triangle_area

    # 计算不规则四边形的面积
    area *= 0.5

    # 计算重心的坐标
    centroid_x /= (6 * area)
    centroid_y /= (6 * area)

    return (centroid_x, centroid_y)

def parallel_line_equation(m, b, distance):
    """
    Calculate the equation of a parallel line given the slope and intercept of the original line
    and the desired distance between the original line and the parallel line.

    Parameters:
        m (float): Slope of the original line.
        b (float): Intercept of the original line.
        distance (float): Desired distance between the original line and the parallel line.

    Returns:
        tuple: A tuple (m_parallel, b_parallel) representing the slope and intercept of the parallel line.
    """
    # The slope of a parallel line is the same as the slope of the original line
    m_parallel = m

    # To find the intercept of the parallel line, we adjust the intercept of the original line
    # based on the distance between the two lines and the direction of the adjustment depends on
    # the sign of the slope (positive or negative)
    adjustment = distance if m > 0 else -distance
    b_parallel = b + adjustment

    return m_parallel, b_parallel
def points_on_line(rc_road, m, b, start_x, end_x, step=1):
    points = []
    x = start_x
    while x <= end_x:
        y = m * x + b
        pt = (x, y)
        if myclass.if_inPoly(rc_road, pt):
            points.append(pt)
        x += step
    return points

#求截距
def interception(slope, point):
    intercept = point[1] - slope * point[0]
    return intercept

#已知綫上一點及其斜率，求直綫方程式
def line_equation(point, slope):
    # Extract the coordinates of the given point
    x1, y1 = point

    # Construct the equation in the form y = mx + b
    b = y1 - slope * x1

    # Return the equation as a string
    equation = f"y = {slope}x + {b}"
    return equation


#平面的2個點畫一直綫，並得到綫上每條綫的坐標
def line_coordinates(point1, point2):
    # 从两个点中提取坐标
    x1, y1 = point1
    x2, y2 = point2

    # 计算直线的斜率
    slope = (y2 - y1) / (x2 - x1) if (x2 - x1) != 0 else None

    # 生成直线上的点坐标
    if slope is not None:  # 处理斜率为无穷大的情况
        # 确定 x 的范围
        min_x = min(x1, x2)
        max_x = max(x1, x2)
        # 生成 x 坐标
        x_coords = [x for x in range(min_x, max_x + 1)]
        # 计算对应的 y 坐标
        y_coords = [y1 + slope * (x - x1) for x in x_coords]
    else:  # 斜率为无穷大，即垂直于 x 轴
        x_coords = [x1] * abs(y2 - y1)
        y_coords = list(range(min(y1, y2), max(y1, y2) + 1))

    # 返回直线上的所有点坐标
    return list(zip(x_coords, y_coords))

# n 经度，lat 纬度，brng 方位角，dist 距离(m)
def get_thirdpoint_coord(pt, brng, dist):
    lat = pt[0]
    lon = pt[1]
    alpha1 = rad(brng)
    sinAlpha1 = math.sin(alpha1)
    cosAlpha1 = math.cos(alpha1)

    tanU1 = (1 - f) * math.tan(rad(lat))
    cosU1 = 1 / math.sqrt((1 + tanU1 * tanU1))
    sinU1 = tanU1 * cosU1
    sigma1 = math.atan2(tanU1, cosAlpha1)
    sinAlpha = cosU1 * sinAlpha1
    cosSqAlpha = 1 - sinAlpha * sinAlpha
    uSq = cosSqAlpha * (a * a - b * b) / (b * b)
    A = 1 + uSq / 16384 * (4096 + uSq * (-768 + uSq * (320 - 175 * uSq)))
    B = uSq / 1024 * (256 + uSq * (-128 + uSq * (74 - 47 * uSq)))

    cos2SigmaM = 0
    sinSigma = 0
    cosSigma = 0
    sigma = dist / (b * A)
    sigmaP = 2 * math.pi
    while math.fabs(sigma - sigmaP) > 1e-12:
        cos2SigmaM = math.cos(2 * sigma1 + sigma)
        sinSigma = math.sin(sigma)
        cosSigma = math.cos(sigma)
        deltaSigma = B * sinSigma * (cos2SigmaM + B / 4 * (cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM)
                                                           - B / 6 * cos2SigmaM * (-3 + 4 * sinSigma * sinSigma) * (
                                                                   -3 + 4 * cos2SigmaM * cos2SigmaM)))
        sigmaP = sigma
        sigma = dist / (b * A) + deltaSigma

    tmp = sinU1 * sinSigma - cosU1 * cosSigma * cosAlpha1
    lat2 = math.atan2(sinU1 * cosSigma + cosU1 * sinSigma * cosAlpha1,
                      (1 - f) * math.sqrt(sinAlpha * sinAlpha + tmp * tmp))
    lamb = math.atan2(sinSigma * sinAlpha1, cosU1 * cosSigma - sinU1 * sinSigma * cosAlpha1)
    C = f / 16 * cosSqAlpha * (4 + f * (4 - 3 * cosSqAlpha))
    L = lamb - (1 - C) * f * sinAlpha * (
            sigma + C * sinSigma * (cos2SigmaM + C * cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM)))

    lon = lon + deg(L)
    lat = deg(lat2)

    return (lat, lon)

## 弧度换成度,x 弧度
def deg(x):
    return x * 180 / math.pi
#度换成弧度
def rad(d):
    return d * math.pi / 180.0
# 斜率
def slopee(p1, p2):
    x = (p2[1] - p1[1]) / (p2[0] - p1[0])
    return x

# calculate the distance between 2 pixel values
def cal_distance(p1, p2):
    return math.sqrt(math.pow((p2[0] - p1[0]), 2) + math.pow((p2[1] - p1[1]), 2))

#e mid point between 2 points
def mid_point(p1, p2):
    return (int((p1[0] + p2[0]) * 0.5), int((p1[1] + p2[1]) * 0.5))

#球面三角法,求2個經緯度距離
def haversine(lat1, lon1, lat2, lon2):
    # 將經緯度從度轉換為弧度
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])

    # Haversine 公式
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * atan2(sqrt(a), sqrt(1-a))
    km_distance = 6371 * c  # 地球半徑為 6371 公里
    distance = km_distance * 1000

    return distance

# 2經緯度距離, unit:cm
def cal_earth_distance(p1, p2):
    radLat1 = rad(p1[0])
    radLat2 = rad(p2[0])
    a = radLat1 - radLat2
    b = rad(p1[1]) - rad(p2[1])
    s = 2 * math.asin(
        math.sqrt(math.pow(math.sin(a / 2), 2) + math.cos(radLat1) * math.cos(radLat2) * math.pow(math.sin(b / 2), 2)))
    s = s * EARTH_REDIUS
    s = s * 1000
    return s

# 由已知經緯度，距離,方位角，求另一點經緯度
def trans(pt, distance, amuith):
    import math
    RE = EARTH_REDIUS * 1000  # radius of eautaor,unit：m
    re = RE * math.cos(pt[0] / 180 * math.pi)  # radius of latitude section
    # 求切面長度占比，和已知點經度相加
    lon2 = pt[1] + distance * math.sin(amuith / 180 * math.pi) / (re * 2 * math.pi) * 360
    lat2 = pt[0] + distance * math.cos(amuith / 180 * math.pi) / (re * 2 * math.pi) * 360
    return (lat2, lon2)

# 2點坐標角度
def cal_angle(pt1, pt2):
    line_angle = math.atan2(abs(pt2[0] - pt1[0]), abs(pt2[1] - pt1[1]))
    return line_angle

# 計算2個經緯度之間的面積
def earth_area(pt1, pt2):
    lon1, lat1, lon2, lat2 = map(math.radians, [pt1[1], pt1[0], pt2[1], pt2[0]])
    r = EARTH_REDIUS * 1000
    hr = abs(r ** 2 * (lon2 - lon1) * (math.sin(lat2) - math.sin(lat1)))
    return hr

# 基于海伦公式计算不规则四边形的面积
def helen_formula(coord):
    coord = np.array(coord).reshape((4, 2))
    # 计算各边的欧式距离
    dis_01 = cal_distance(coord[0], coord[1])
    dis_12 = cal_distance(coord[1], coord[2])
    dis_23 = cal_distance(coord[2], coord[3])
    dis_31 = cal_distance(coord[3], coord[1])
    dis_13 = cal_distance(coord[0], coord[3])
    p1 = (dis_01 + dis_12 + dis_13) * 0.5
    p2 = (dis_23 + dis_31 + dis_13) * 0.5
    # 计算两个三角形的面积
    area1 = np.sqrt(p1 * (p1 - dis_01) * (p1 - dis_12) * (p1 - dis_13))
    area2 = np.sqrt(p2 * (p2 - dis_23) * (p2 - dis_31) * (p2 - dis_13))
    return area1 + area2

# 基于向量积计算不规则四边形的面积
def vector_product(coord):
    coord = np.array(coord).reshape((4, 2))
    temp_det = 0
    for idx in range(3):
        temp = np.array([coord[idx], coord[idx + 1]])
        temp_det += np.linalg.det(temp)
    temp_det += np.linalg.det(np.array([coord[-1], coord[0]]))
    return temp_det * 0.5

def aera_rectangle(aer_left, aer_top, aer_right, aer_bottom):
    w = abs(aer_right - aer_left)
    h = abs(aer_bottom - aer_top)
    return w * h


# polygon aera and perimeter of serveral points(lat,lon)
def earth_aera(pt_array):
    geod = Geodesic.WGS84
    p = geod.Polygon()
    for pt in pt_array:
        p.AddPoint(pt[0], pt[1])
    num, perim, aera = p.Compute()
    return (num, perim, aera)

# computing waypoints
def waypoints(pt1, pt2, geodesic, bsimple):
    geod = Geodesic.WGS84
    l = geod.InverseLine(pt1[0], pt1[1], pt2[0], pt2[1])
    ds = geodesic * 0.01  #unit: meter
    ds = 0.03
    n = int(math.ceil(l.s13 / ds))
    rt = []
    for i in range(n + 1):
        s = min(ds * i, l.s13)
        g = l.Position(s, Geodesic.STANDARD | Geodesic.LONG_UNROLL)
        if bsimple:
            elem = [g['lat2'], g['lon2']]
            # print(elem)
        else:
            elem = [g['s12'], g['lat2'], g['lon2'], g['azi2']]
            # print(elem)
        rt.append(elem)
    return rt

#60里等于111.12公里， 等于11112000 公分

def waypoints_arc(pt1, pt2):
    geod = Geodesic.WGS84
    l = geod.InverseLine(pt1[0], pt1[1], pt2[0], pt2[1], Geodesic.LATITUDE | Geodesic.LONGITUDE)
    da = 1111200;
    n = int(math.ceil(l.a13 * da));
    da = l.a13 / n
    fp = open("/data/trans/waypoints_arc.txt", "w")
    for i in range(n + 1):
        a = da * i
        g = l.ArcPosition(a, Geodesic.LATITUDE | Geodesic.LONGITUDE | Geodesic.LONG_UNROLL)
        str = "{:.2f} {:.8f} {:.8f} {:.8f}".format(g['a12'], g['lat2'], g['lon2'], g['azi1'])
        fp.write(str)
        fp.write("\n")
    fp.close()

def LineDDA(start, end):
    points = []
    start_x = start[0]
    start_y = start[1]
    end_x = end[0]
    end_y = end[1]
    delta_x = end_x - start_x
    delta_y = end_y - start_y

    if abs(delta_x) > abs(delta_y):
        steps = abs(delta_x)
    else:
        steps = abs(delta_y)

    x_step = delta_x / steps
    y_step = delta_y / steps

    x = start_x
    y = start_y
    while steps >= 0:
        points.append([round(x), round(y)])
        x += x_step
        y += y_step
        steps -= 1
    return points

def MPI_waypoints(pt1, pt2, bsimple, rank, pname, comm):
    geod = Geodesic.WGS84
    l = geod.InverseLine(pt1[0], pt1[1], pt2[0], pt2[1])
    ds = 0.03  #unit: meter
    n = int(math.ceil(l.s13 / ds))
    rt = []
    for i in range(n + 1):
        s = min(ds * i, l.s13)
        g = l.Position(s, Geodesic.STANDARD | Geodesic.LONG_UNROLL)
        if bsimple:
            elem = [g['lat2'], g['lon2']]
            # print(elem)
        else:
            elem = [g['s12'], g['lat2'], g['lon2'], g['azi2']]
            # print(elem)
        rt.append(elem)
    return rt


def create_aerialmap(lte, rte, lbe, rbe, home_path, geodesic, cur, conn):
    sql = "delete from aerialdata"
    cur.execute(sql)
    conn.commit()

    w1 = waypoints(lte, rte, geodesic, True)
    w2 = waypoints(lbe, rbe, geodesic, True)
    h1 = waypoints(lte, lbe, geodesic, True)
    h2 = waypoints(rte, rbe, geodesic, True)
    lw1 = len(w1)
    lw2 = len(w2)
    lh1 = len(h1)
    lh2 = len(h2)
    width = 0
    height = 0
    pts = []
    max_h = 0
    min_h = 500000
    if lw1 <= lw2:
        width = lw1
    else:
        width = lw2
    if lh1 <= lh2:
        height = lh1
    else:
        height = lh2
    start =datetime.now()
    for i in range(width):
        h = waypoints(w1[i], w2[i], geodesic, True)
        pts.append(h)
        if len(h) > max_h:
            max_h = len(h)
        if len(h) < min_h:
            min_h = len(h)
    # duration = cla.get_duration(start, "begin time:", True)
    im = Image.new("RGB", (width, min_h), (255, 255, 255))
    aerialmap = home_path + "aerialmap.jpg"
    im.save(aerialmap)
    # insert into db
    for x in range(width):
        p = pts[x]
        for y in range(min_h):
            p1 = p[y]
            lat = p1[0]
            lon = p1[1]
            str = " (%d,%d,%15.8f,%15.8f, -1, -1)" % (x, y, lat, lon)
            strsql = "insert into aerialdata (x, y, lat, lon, image_x, image_y) values " + str
            cur.execute(strsql)
            print(x, y, lat, lon)
    conn.commit()