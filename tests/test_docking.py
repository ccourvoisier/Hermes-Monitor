import unittest
from docking import Rect, top_position, horizontal_fraction
class DockTests(unittest.TestCase):
    def setUp(self):self.area=Rect(0,0,1920,1080)
    def test_default(self):
        self.assertEqual(top_position(self.area,150),(1365,0))
    def test_same_anchor_across_modes(self):
        for width in (150,460,600):
            x,y=top_position(self.area,width,.75)
            self.assertEqual(x+width//2,1440)
            self.assertEqual(y,0)
    def test_screen_edges(self):
        self.assertEqual(top_position(self.area,460,0),(0,0))
        self.assertEqual(top_position(self.area,460,1),(1460,0))
    def test_negative_screen_and_top_taskbar(self):
        area=Rect(-1920,40,1920,1040)
        self.assertEqual(top_position(area,150,.75),(-555,40))
        self.assertEqual(horizontal_fraction(area,-480),.75)
    def test_oversized_and_invalid(self):
        self.assertEqual(top_position(Rect(0,0,100,100),150), (0,0))
        self.assertEqual(top_position(self.area,150,"bad"),(1365,0))
        self.assertEqual(top_position(self.area,150,float("nan")),(1365,0))
    def test_drag_fraction(self):
        f=horizontal_fraction(self.area,400)
        self.assertEqual(top_position(self.area,150,f),(325,0))
