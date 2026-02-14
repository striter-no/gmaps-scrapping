import math, asyncio, aiohttp, os
from aiohttp_socks import ProxyConnector, SocksVer
from PIL import Image
import argparse

TOR_SOCKS = "127.0.0.1", 9050

def progress(width, percentage, mchar, echar):

    to_fill = mchar * round(width * percentage)
    to_fill += echar * (width - round(width * percentage))

    print(f"\33[2K\r[{to_fill}] {percentage * 100:.2f}%", end = "")

def lat_lon_to_tile(lat, lon, zoom):
    lat = max(min(lat, 85.0511), -85.0511)
    x = int((lon + 180) / 360 * (2 ** zoom))
    
    lat_rad = lat * math.pi / 180
    y = int((1 - math.log(math.tan(lat_rad) + 1 / math.cos(lat_rad)) / math.pi) / 2 * (2 ** zoom))
    
    return x, y

def get_images_around(lat, lon, zoom, rect_size, version=1008):
    x_0, y_0 = lat_lon_to_tile(lat, lon, zoom)

    links = []
    for y in range(y_0 - rect_size, y_0 + rect_size):
        for x in range(x_0 - rect_size, x_0 + rect_size):
            links.append(
                (f"https://khms.google.com/kh/v={version}?x={x}&y={y}&z={zoom}", x, y)
            )
    
    return x_0, y_0, links

async def version_checker(session: aiohttp.ClientSession, url, version):
    async with session.get(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:147.0) Gecko/20100101 Firefox/147.0"}) as r:
        return r.status == 200, version

async def downloader(session: aiohttp.ClientSession, tmp_dir, url: str, x, y):#, images: list[list[str]]):
    async with session.get(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:147.0) Gecko/20100101 Firefox/147.0"}) as r:
        # if r.status != 200:
        #     raise RuntimeError(f"Error: {r.status} code\n\n{await r.read()}")
        if r.status == 403:
            raise RuntimeError(f"Google aborted request, bot detected:\n\n{await r.read()}")
        if r.status == 404:
            raise RuntimeError(f"Google returned 404, check your lat/lon or decrease the zoom")
        with open(f"{tmp_dir}/map_{x}_{y}.jpg", "wb") as f:
            f.write(await r.read())

async def check_versions(base_dot: tuple[int, int], zoom: int):
    connector = ProxyConnector(
        host=TOR_SOCKS[0],
        port=TOR_SOCKS[1],
        rdns=True
    )
    
    session = aiohttp.ClientSession(connector=connector)
    
    links = [
        (version, f"https://khms.google.com/kh/v={version}?x={base_dot[0]}&y={base_dot[1]}&z={zoom}") for version in range(0, 1009)
    ]

    versions = []
    tasks = []
    async with asyncio.TaskGroup() as tg:
        all_l = len(links)
        for i, l in enumerate(links):
            task = tg.create_task(version_checker(session, l[1], l[0]))
            tasks.append(task)

        total = len(tasks)
        completed = 0
        for i, task in enumerate(asyncio.as_completed(tasks)):
            iss, ver = await task
            if iss:
                versions.append(ver)
            completed += 1
            progress(100, completed/total, '=', ' ')
    
    print(f"\nDone version gathering: {', '.join([f'{v}' for v in versions])}")

    await session.close()
    return sorted(versions)

async def download_links(tmp_dir, links: list[str]):
    connector = ProxyConnector(
        host=TOR_SOCKS[0],
        port=TOR_SOCKS[1],
        rdns=True
    )
    
    session = aiohttp.ClientSession(connector=connector)
    
    tasks = []
    async with asyncio.TaskGroup() as tg:
        all_l = len(links)
        for i, l in enumerate(links):
            task = tg.create_task(downloader(session, tmp_dir, l[0], l[1], l[2]))
            tasks.append(task)

        total = len(tasks)
        completed = 0
        for i, task in enumerate(asyncio.as_completed(tasks)):
            result = await task
            completed += 1
            progress(100, completed/total, '=', ' ')
    
    print("\nDone gathering tiles")

    await session.close()

def create_image_grid(images, rows, cols, output_path):
    cell_width = images[0].width
    cell_height = images[0].height
    
    grid_width = cell_width * cols
    grid_height = cell_height * rows
    result = Image.new('RGB', (grid_width, grid_height))
    
    for idx, img in enumerate(images):
        if idx >= rows * cols:
            break
            
        row = idx // cols
        col = idx % cols
        
        x = col * cell_width
        y = row * cell_height
        
        result.paste(img, (x, y))
    
    result.save(output_path)
    return result

def convert_collage(coordinates: list[tuple[int, int]], rect_size, x0, y0, tmp_dir, output = "map_output.jpg"):
    data = [[None for x in range(rect_size * 2)] for y in range(rect_size * 2)]

    for (x, y) in coordinates:
        data[y][x] = Image.open(f"{tmp_dir}/map_{x + x0 - rect_size}_{y + y0 - rect_size}.jpg")
    
    images = []
    for y in data:
        for i in y:
            images.append(i)
    
    create_image_grid(images, rect_size * 2, rect_size * 2, output)

async def get_large_image(
        lat, lon, zoom, rect, tmp_dir, output, version
):
    x0, y0, links = get_images_around(lat, lon, zoom, rect, version)
    coords = [(x - x0 + rect, y - y0 + rect) for (_, x, y) in links]
    await download_links(tmp_dir, links)
    convert_collage(coords, rect, x0, y0, tmp_dir, output)

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lat", "-t", help="Latitude (coordinate of the point)", required=True, type=float)
    parser.add_argument("--lon", "-n", help="Longtitude (coordinate of the point)", required=True, type=float)
    parser.add_argument("--zoom", "-z", help="Zoom (max 21)", default=15, type=int)
    parser.add_argument("--rect", "-r", help="Rect size for the image", default=4, type=int)
    parser.add_argument("--dir", "-d", help="Directory for storing tiles", default="/tmp/gmap_downloader", type=str)
    parser.add_argument("--path", "-p", help="Path for final image", default="output_map.png", type=str)
    parser.add_argument("--version", "-v", help="Version of the map", default=1008, type=int)
    args = parser.parse_args()

    os.makedirs(args.dir, exist_ok=True)

    settings = args.lat, args.lon, args.zoom
    rect = args.rect
    
    # frames = []
    # versions = await check_versions(lat_lon_to_tile(*settings), settings[-1])
    await get_large_image(*settings, rect, args.dir, args.path, args.version) # versions[-1]

    # for v in versions:
    #     print(f"Version {v}")
    #     await get_large_image(*settings, rect, f"./gif/img_{v}.jpg", v)
    #     frames.append(Image.open(f"./gif/img_{v}.jpg"))
    
    # frames[0].save(
    #     'timeline.gif',
    #     save_all      = True,
    #     append_images = frames[1:],
    #     duration      = 100,
    #     loop          = 0,
    #     optimize      = True
    # )

if __name__ == "__main__":
    asyncio.run(main())
