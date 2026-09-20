import sys
import cv2
import os
from os import path
from random import randint
import random
from datetime import datetime
from shapely import geometry
trackerTypes = ['BOOSTING', 'MIL', 'KCF', 'TLD', 'MEDIANFLOW', 'GOTURN', 'MOSSE', 'CSRT']
mediatypes = ['video', 'image_dir', 'image']


def random_color():
    b = random.randint(0, 255)
    g = random.randint(0, 255)
    r = random.randint(0, 255)
    return (b, g, r)
#产生一个随机颜色表
def create_random_color_table(sizes):
    ret = []
    for i in range(sizes):
        x = random_color()
        ret.append(x)
    return ret
def if_inPoly(polygon, Points):
    line = geometry.LineString(polygon)
    point = geometry.Point(Points)
    polygon = geometry.Polygon(line)
    return polygon.contains(point)
def coord_str_list(coord_str, data_type):
    a = coord_str.split(',')
    x1 = float(a[0])
    y1 = float(a[1])
    pt = (x1, y1)
    if data_type == 'int':
        pt = (int(x1), int(y1))
    return pt
def round_int(num):
    rt = int(round(round(round(num, 2), 1)))
    return rt

def add_slash(str):
    n = len(str)
    if str[n-1] != "/":
        str = str+ "/"
    return str

def get_duration(start, prompt, show_prompt):
    end = datetime.now()
    duration = end -start
    if show_prompt:
        print(prompt, duration)
    return duration

def ptInRect(point, rect):
    x1 = rect[0]
    y1 = rect[1]
    x2 = rect[2]
    y2 = rect[3]
    x = point[0]
    y = point[1]
    if (x1 < x and x < x2):
        if (y1 < y and y < y2):
            return True
    return False


def produce_color():
    b = random.randint(0, 255)
    g = random.randint(0, 255)
    r = random.randint(0, 255)
    return (b, g, r)


class myKcf(object):
    def __init__(self, track_type, mediatype, media_path):
        self.trackname = track_type
        self.tracker = None
        self.mediatype = 'image_dir'
        self.media_path = media_path
        self.bboxes = []
        self.colors = []
        # self.tracker = createTrackerByName(self.trackname)

    def trackerCreation(trackerType):
        obj_tracker = None
        if trackerType == trackerTypes[0]:
            obj_tracker = cv2.legacy.TrackerBoosting.create()
        elif trackerType == trackerTypes[1]:
            obj_tracker = cv2.legacy.TrackerMIL.create()
        elif trackerType == trackerTypes[2]:
            obj_tracker = cv2.legacy.TrackerKCF.create()
        elif trackerType == trackerTypes[3]:
            obj_tracker = cv2.legacy.TrackerTLD.create()
        elif trackerType == trackerTypes[4]:
            obj_tracker = cv2.legacy.TrackerMedianFlow.create()
        elif trackerType == trackerTypes[5]:
            obj_tracker = cv2.legacy.TrackerGOTURN.create()
        elif trackerType == trackerTypes[6]:
            obj_tracker = cv2.legacy.TrackerMOSSE.create()
        elif trackerType == trackerTypes[7]:
            obj_tracker = cv2.legacy.TrackerCSRT.create()
        else:
            obj_tracker = None
        return obj_tracker

    def kcf_tracking(self, frameid, bboxes):
        self.create_roi(bboxes)
        info = self.dir_tracking(frameid, bboxes)
        self.bboxes = []
        return info

    def create_roi(self, boxes):
        for box in boxes:
            self.bboxes.append(box)
            self.colors.append((randint(64, 255), randint(64, 255), randint(64, 255)))

    def dir_tracking_mouse(self, begin_frameid, bboxes):
        # 创建多跟踪器对象
        data = []
        colors = []
        multiTracker = cv2.legacy.MultiTracker_create()
        files = os.listdir(self.media_path)
        s = "scene_%03d.jpg" % begin_frameid
        first_image = path.join(self.media_path, s)
        frame = cv2.imread(first_image)
        cv2.namedWindow('traffic', cv2.WINDOW_NORMAL)
        cv2.resizeWindow('traffic', 960, 540)
        color = produce_color()

        while True:
            bbox = cv2.selectROI('traffic', frame)
            bboxes.append(bbox)
            colors.append((randint(64, 255), randint(64, 255), randint(64, 255)))
            print("Press q to quit selecting boxes and start tracking")
            print("Press any other key to select next object")
            k = cv2.waitKey(0)
            if (k == 113):  # q is pressed
                break
        frameid = begin_frameid
        # 初始化多跟踪器
        for bbox in bboxes:
            t = cv2.legacy.TrackerCSRT.create()
            multiTracker.add(t, frame, bbox)
        # 处理视频并跟踪对象
        index = begin_frameid
        duplicate = 0
        for frameid in range(len(files)):
            if frameid < begin_frameid:
                continue
            s = "scene_%03d.jpg" % frameid
            file = path.join(self.media_path, s)
            print(file)
            frame = cv2.imread(file)
            # 获取后续帧中对象的更新位置
            ret, boxes = multiTracker.update(frame)
            # 绘制跟踪的对象
            for i, newbox in enumerate(boxes):
                p1 = (int(newbox[0]), int(newbox[1]))
                p2 = (int(newbox[0] + newbox[2]), int(newbox[1] + newbox[3]))
                data.append((p1, p2))
                cv2.rectangle(frame, p1, p2, color, 2, 1)
                if p2[1] < 100:
                    return data
            # show frame
            cv2.imshow('traffic', frame)
            # quit on ESC button
            if cv2.waitKey(1) == 27:  # Esc pressed
                break
            index = index + 1
        return data

    def dir_tracking(self, begin_frameid, bboxes):
        font = cv2.FONT_HERSHEY_SIMPLEX
        # 创建多跟踪器对象
        data = []
        colors = []
        multiTracker = cv2.legacy.MultiTracker_create()
        files = os.listdir(self.media_path)
        s = "scene_%03d.jpg" % begin_frameid
        first_image = path.join(self.media_path, s)
        frame = cv2.imread(first_image)
        cv2.namedWindow('traffic', cv2.WINDOW_NORMAL)
        cv2.resizeWindow('traffic', 960, 540)
        color = produce_color()

        # while True:
        #    bbox = cv2.selectROIs('traffic', frame)
        #    bboxes.append(bbox)
        #    colors.append((randint(64, 255), randint(64, 255), randint(64, 255)))
        #    print("Press q to quit selecting boxes and start tracking")
        #    print("Press any other key to select next object")
        #    k = cv2.waitKey(0)
        #    if (k == 113):  # q is pressed
        #        break
        frameid = begin_frameid
        # 初始化多跟踪器
        for bbox in bboxes:
            t = cv2.legacy.TrackerCSRT.create()
            multiTracker.add(t, frame, bbox)
        # 处理视频并跟踪对象
        index = begin_frameid
        for frameid in range(len(files)):
            if frameid < begin_frameid:
                continue
            s = "scene_%03d.jpg" % frameid
            s1 = "begin_frame: %d" % begin_frameid
            file = path.join(self.media_path, s)
            print(file)
            frame = cv2.imread(file)
            cv2.putText(frame, s, (30, 50), font, 1.0, (255, 255, 0), 2)
            cv2.putText(frame, s1, (30, 100), font, 1.0, (255, 255, 0), 2)
            # 获取后续帧中对象的更新位置
            ret, boxes = multiTracker.update(frame)

            for i, newbox in enumerate(boxes):
                p1 = (int(newbox[0]), int(newbox[1]))
                p2 = (int(newbox[0] + newbox[2]), int(newbox[1] + newbox[3]))

                data.append((p1, p2))
                cv2.rectangle(frame, p1, p2, color, 2, 1)

                if p2[1] < 150 and len(data) > 50:
                    # 判斷上下行
                    direction = 'upword'
                    rt = [direction, data]
                    return rt
                if p2[1] > (frame.shape[0] - 150) and len(data) > 50:
                    # 判斷上下行
                    direction = 'downword'
                    rt = [direction, data]
                    return rt
            # show frame
            cv2.imshow('traffic', frame)
            # quit on ESC button
            if cv2.waitKey(1) == 27:  # Esc pressed
                break
            index = index + 1
        direction = 'static'
        rt = [direction, data]
        return rt

def video_capture(name, out_path):
    cap = cv2.VideoCapture(name)
    index = 0
    while cap.isOpened():
        ret, frame = cap.read()
        # if frame is read correctly ret is True
        if not ret:
            print("Can't receive frame (stream end?). Exiting ...")
            break
        width = frame.shape[1]
        height = frame.shape[0]
        if width != 1920 or height != 1080:
            frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_LINEAR)
        imagename = out_path + "scene_%03d.jpg" % index
        cv2.imwrite(imagename, frame)
        index = index +1
    cap.release()
