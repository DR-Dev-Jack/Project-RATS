import numpy as np
import pandas as pd
import openmeteo_requests
import requests_cache
from retry_requests import retry
import math as m
import plotly.express as px
from geopy.distance import geodesic

cache_session = requests_cache.CachedSession('.cache', expire_after = 900)
retry_session = retry(cache_session, retries = 5, backoff_factor = 0.2)
openmeteo = openmeteo_requests.Client(session = retry_session)

def analyse_height(file_adres):
    avg_taken = False
    j = 0
    height = [] # heigh using pressure and temperature
    height_velocity = [0]
    z_cord = [0] # heigh using accelerometer
    z_v = [0] # velocity on z axis
    x_cord = [0] # x coordinate using accelerometer
    x_v = [0] # velocity on x axis
    y_cord = [0] # y coordinate using accelerometer
    y_v = [0] # velocity on y axis
    pitch = 0
    roll = 0
    yaw = 0
    gyro_offset_z = 0
    gyro_offset_x = 0
    gyro_offset_y = 0
    accel_ref_x = 0
    accel_ref_y = 0
    accel_ref_z = 0
    point_b = None
    old_point_b_index = 0


    R = np.eye(3)  # Initialize rotation matrix as identity

    data = pd.read_csv(file_adres)
    temp = data['temperature'].to_numpy()
    press = data['air pressure'].to_numpy()
    z_accel = data['az'].to_numpy()
    x_accel = data['ax'].to_numpy()
    y_accel = data['ay'].to_numpy()
    ang_vel_accel_z = data['gz'].to_numpy()
    ang_vel_accel_x = data['gx'].to_numpy()
    ang_vel_accel_y = data['gy'].to_numpy()
    lat = data['latitude'].to_numpy()
    lon = data['longitude'].to_numpy()
    time = data['timestamp'].to_numpy()

    while time[j] < time[0]+15000: # get rocket avrages from 15 seconds setup.
        gyro_offset_z += ang_vel_accel_z[j]
        gyro_offset_x += ang_vel_accel_x[j]
        gyro_offset_y += ang_vel_accel_y[j]

        accel_ref_x += x_accel[j]
        accel_ref_y += y_accel[j]
        accel_ref_z += z_accel[j]

        j += 1
    gyro_offset_z /= j
    gyro_offset_x /= j
    gyro_offset_y /= j

    gravity_reference = np.array([accel_ref_x / j, accel_ref_y / j, accel_ref_z / j])
    height.append(calc_height(temp[0]+273.15, press[0], press[0])) # because using len(time)-1 to compensate for i+1 height is missing one value, needed for velocity calculation and avoid error in plotting because of diffrent lenght arrays.
    for i in range(len(time)-len(time[:j])-1): # loop to handle each data point
        delta_time = (time[j+i+1]-time[j+i])/1000 # convert time to seconds

        pitch = (ang_vel_accel_y[j+i+1] - gyro_offset_y) * delta_time #add acceleration
        roll = (ang_vel_accel_x[j+i+1] - gyro_offset_x) * delta_time #, detracting ofset
        yaw = (ang_vel_accel_z[j+i+1] - gyro_offset_z) * delta_time #and multiply by time

        #rotation matrixes: https://en.wikipedia.org/wiki/Rotation_matrix
        roll_matrix = np.array([[1, 0, 0],
                               [0, m.cos(roll), -m.sin(roll)], 
                               [0, m.sin(roll), m.cos(roll)]])
        pitch_matrix = np.array([[m.cos(pitch), 0, m.sin(pitch)], 
                                [0, 1, 0], 
                                [-m.sin(pitch), 0, m.cos(pitch)]])
        yaw_matrix = np.array([[m.cos(yaw), -m.sin(yaw), 0], 
                              [m.sin(yaw), m.cos(yaw), 0], 
                              [0, 0, 1]])

        # open matrix with frame of refrence of the rocket
        relative_perspective = np.array([x_accel[j+i+1], y_accel[j+i+1], z_accel[j+i+1]])
        dR = yaw_matrix @ pitch_matrix @ roll_matrix # calculate the rotation matrix for this time step
        R = R @ dR # update global rotation matrix
        absolute_perspective = R @ relative_perspective # transform the relative perspective to the absolute frame
        end_result = absolute_perspective - gravity_reference # subtract the gravity reference

        x_v.append(x_v[-1] + end_result[0] * delta_time)
        y_v.append(y_v[-1] + end_result[1] * delta_time)
        z_v.append(z_v[-1] + end_result[2] * delta_time)

        x_cord.append(x_cord[-1] + x_v[-1] * delta_time)
        y_cord.append(y_cord[-1] + y_v[-1] * delta_time)
        z_cord.append(z_cord[-1] + z_v[-1] * delta_time)

        height.append(calc_height(temp[j+i+1]+273.15, press[j+i+1], press[0]))

        # |---------------------------------------------------------------------------|
        # | This code might not work because x and y aren't aligned with lat and lon! |
        # |---------------------------------------------------------------------------|

        if lat[j+i+1] != 0 and lon[j+i+1] != 0 and (lat[j+i+1] != lat[j+i] or lon[j+i+1] != lon[j+i]): # look if location changed
            if point_b is None: # if this is the first point, make this b
                point_b = (lat[j+i+1], lon[j+i+1]) # lat than lon
                old_point_b_index = len(x_cord) - 1 # save where point_b happened in x_cord
            else:
                point_a = (point_b[0], point_b[1])
                point_b = (lat[j+i+1], lon[j+i+1])

                gps_x = geodesic(point_a, (point_a[0], point_b[1])).meters # get distamce
                if point_b[1] < point_a[1]: # distance is absolute
                    gps_x = -gps_x # so make it negative if point_b is west of point_a

                gps_y = geodesic(point_a, (point_b[0], point_a[1])).meters
                if point_b[0] < point_a[0]: # distance is absolute
                    gps_y = -gps_y # so make it negative if point_b is south of point_a

                imu_x = x_cord[-1] - x_cord[old_point_b_index]
                imu_y = y_cord[-1] - y_cord[old_point_b_index]

                error_x = imu_x - gps_x # calculate how wrong i was
                error_y = imu_y - gps_y

                num_points = len(x_cord) - old_point_b_index
                ramp = np.linspace(0, 1, num_points) # complicated math to make the distance correct acording to the GPS, but keep all IMU detail relative correct.

                # Subtract the drift ramp and save it back into x_cord and y_cord
                x_cord[old_point_b_index : len(x_cord)] = np.array(x_cord[old_point_b_index : len(x_cord)]) - (ramp * error_x)
                y_cord[old_point_b_index : len(x_cord)] = np.array(y_cord[old_point_b_index : len(x_cord)]) - (ramp * error_y)
                old_point_b_index = len(x_cord) - 1

                # change speed to gps speed, otherwise drift will still add up.
                dt_gps = (time[j+i+1] - old_gps_time) / 1000.0
                x_v[-1] = gps_x / dt_gps
                y_v[-1] = gps_y / dt_gps
                old_gps_time = time[j+i+1]

    min_len = min(len(time), len(height))
    time = time[:min_len]
    height = height[:min_len]

    smooth_height = pd.Series(height).rolling(window=10, min_periods=1, center=True).mean().to_numpy()
    height_velocity = np.gradient(smooth_height, time/1000)

    df = pd.DataFrame(dict(
            t=time/1000- time[0]/1000,  # Convert timestamp to seconds
            h=height,
        ))

    df2 = pd.DataFrame(dict(
                x=x_cord,
                y=y_cord,
                z=z_cord,
            ))
    
    # df2 = pd.DataFrame(dict(
    #     x=lat,
    #     y=lon,
    #     z=height,
    # ))


    df3 = pd.DataFrame(dict(
            t=time/1000- time[0]/1000,  # Convert timestamp to seconds
            v=height_velocity,
        ))

    return df, df2, df3

def get_live_data(url, params):
    try:
        responses = openmeteo.weather_api(url, params = params)
        response = responses[0]
        current = response.Current()
        current_temperature_2m = current.Variables(0).Value()
        current_wind_speed_10m = current.Variables(1).Value()
        current_wind_direction_10m = current.Variables(2).Value()
        current_surface_pressure = current.Variables(3).Value()
        temprature_in_kelvin = current_temperature_2m + 273.15
        pressure_in_pascal = current_surface_pressure * 100
        print("tempratuur: ", current_temperature_2m)
        print("wind speed: ", current_wind_speed_10m)
        print("wind direction: ", current_wind_direction_10m)
        print("pressure: ", current_surface_pressure)
        return temprature_in_kelvin, current_wind_speed_10m, pressure_in_pascal, current_wind_direction_10m
    except Exception as e:
        print("Using default values due to error fetching live data:", e)
        return 288, 5, 102300, 90  # Return default values in case of error

def read_motor_curve_file(adress, skip):
    data = pd.read_csv(adress, skiprows=skip)

    time = data['Time (s)'].to_numpy()
    thrust = data['Thrust (N)'].to_numpy()

    return time, thrust

def calc_luchtdichtheid(R, T, h, g, Po):
    M = float(2.9*10**-2)
    t_op_hoogte = T-(6.5e-3*h)
    presure_at_height = Po * m.e**((-1.0 * M*g*h)/(R*t_op_hoogte))
    luchtdichtheid = presure_at_height/(R*t_op_hoogte)
    return luchtdichtheid

def calc_height(T, P, Po, R=287, g = 9.81):
    hoogte = (R*T)/g * m.log(Po/P)
    return hoogte

def calc_k (p, A, cd):
    return .5*p*A*cd #p is luchtdichtheid, A is oppervlak, cd is drag coefficient

def calc_drag (k, speed):
    return k * speed * abs(speed)

def calc_speed(fsd, rP, Fext, mass, goniometrie):
    if goniometrie == "sin":
        fn = fsd*m.sin(rP) + Fext
    else:
        fn = fsd*m.cos(rP) + Fext
    return fn/mass

def calc_pitch(rocket_pitch, angular_velocity, wind_speed, rocket_speed, wind_direction, axis, p, A, cd, mass, lenght, dt=0.01):
    d = lenght /2
    k = calc_k(p, A, cd)

    if axis == "x":
        wind_speed *= m.sin(m.radians(wind_direction))
    elif axis == "y":
        wind_speed *= m.cos(m.radians(wind_direction))

    target_angle = m.atan2(rocket_speed, wind_speed)
    angle_error = rocket_pitch - target_angle
    
    Fwind = wind_speed**2 * k * angle_error #special!!!
    I = 1/12*mass*lenght**2 # traagsheidsmoment
    Torque = -Fwind * d # d should be the distance from the center of mass to the point where the force is applied
    torque_dampening = angular_velocity * 0.3 # 0.3 is an estimate
    torque_total = Torque-torque_dampening
    angular_acceleration = torque_total/I
    angular_velocity += angular_acceleration*dt
    rocket_pitch += angular_velocity*dt
    return rocket_pitch, angular_velocity, Fwind

def calc_plot_values (mass, g, R, Ar, rcd, pcd, fuel, bt, delay, Ap, length, has_parachute, file_adres, color, skip_lines, latitude, longitude, dt=0.01):
    hcalc, xcalc, ycalc, tcalc, vcalc = [], [], [], [], []
    t = h = x = y = vh = vx = vy = burned_weight = total = 0
    rP = rPx = rPy = aV = aVx = aVy = Fwindx = Fwindy = 0

    newton_time, newton = read_motor_curve_file(file_adres, skip_lines)

    api_acces_point = "https://api.open-meteo.com/v1/forecast"
    location_and_etc = {
        "latitude": latitude,
        "longitude": longitude,
        "current": ["temperature_2m", "wind_speed_10m", "wind_direction_10m", "surface_pressure"],
        "wind_speed_unit": "ms",
    }

    T, current_wind, pressure, wind_direction = get_live_data(api_acces_point, location_and_etc)

    gravitatie_c = 6.67e-11
    mass_earth = 5.97e24
    radius_earth = 6.364844e6

    for i in range(int(newton_time[-1]/dt)):
        total += np.interp(i*dt, newton_time, newton)

    check = False
    while h >= 0:
        h += vh*dt
        x += vx*dt
        y += vy*dt

        tcalc.append(t)
        hcalc.append(h)
        xcalc.append(x)
        ycalc.append(y)
        vcalc.append(vh)

        fs = np.interp(t, newton_time, newton)
        luchtdichtheid = calc_luchtdichtheid(R, T, h, g, pressure)
        if t > bt + delay and has_parachute:
            k = calc_k(luchtdichtheid, Ap, pcd)
        else:
            k = calc_k(luchtdichtheid, Ar, rcd)
        fd = calc_drag(k, vh)
        burned_weight += fs * dt
        minus_weight = burned_weight / total * fuel

        fz = gravitatie_c * (((mass - minus_weight) * mass_earth) / (radius_earth + h) ** 2)

        fnorm = fz
        if fs > fz:
            check = True

        if check:
            fnorm = 0

        vh += calc_speed(fs-fd, rP, fnorm-fz, mass-minus_weight, "cos")*dt
        vx += calc_speed(fs-fd, rPx, Fwindx, mass-minus_weight, "sin")*dt
        vy += calc_speed(fs-fd, rPy, Fwindy, mass-minus_weight, "sin")*dt

        rPy, aVy, Fwindy = calc_pitch(rPy, aVy, current_wind, vh, wind_direction,"y", luchtdichtheid, Ar, rcd, mass, length)
        rPx, aVx, Fwindx = calc_pitch(rPx, aVx, current_wind, vh, wind_direction,"x", luchtdichtheid, Ar, rcd, mass, length)
        rP, aV, trash = calc_pitch(rP, aV, current_wind, vh, wind_direction,"z", luchtdichtheid, Ar, rcd, mass, length)

        t += dt

    df = pd.DataFrame(dict(
        y=ycalc,
        x=xcalc,
        z=hcalc,
    ))

    df2 = pd.DataFrame(dict(
        t=tcalc,
        h=hcalc,
    ))

    df3 = pd.DataFrame(dict(
        t=tcalc,
        v=vcalc,
    ))

    return df, df2, df3
