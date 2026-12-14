import unittest
from docking import Rect, free_position
class DockTests(unittest.TestCase):
    def setUp(self):self.area=Rect(0,0,1920,1080)
    def test_center_empty(self):
        self.assertEqual(free_position(self.area,150,24,[]),(885,0))
    def test_next_to_existing(self):
        self.assertEqual(free_position(self.area,150,24,[Rect(810,0,300,10)]),(1116,0))
    def test_left_if_right_unavailable(self):
        self.assertEqual(free_position(self.area,150,24,[Rect(1700,0,220,10)]),(1544,0))
    def test_second_row(self):
        self.assertEqual(free_position(self.area,150,24,[Rect(0,0,1920,24)]),(885,30))
    def test_negative_screen(self):
        area=Rect(-1920,0,1920,1080)
        self.assertEqual(free_position(area,150,24,[Rect(-1100,0,300,10)]),(-794,0))
    def test_no_space(self):
        self.assertIsNone(free_position(Rect(0,0,200,30),150,24,[Rect(0,0,200,30)]))
    def test_multiple_docks(self):
        occupied=[Rect(700,0,300,24),Rect(1006,0,200,24)]
        x,y=free_position(self.area,460,620,occupied)
        self.assertEqual(y,0)
        for r in occupied:self.assertTrue(x+460+6<=r.x or x>=r.right+6)
