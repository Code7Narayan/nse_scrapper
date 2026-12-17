import pymysql

conn = pymysql.connect(
    host="135.125.65.213",
    port=3306,
    user="finance",
    password="Rahulecs@123",
    database="llqzqipe_finance"
)

print("CONNECTED SUCCESSFULLY")