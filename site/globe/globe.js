// The globe on the website's first page: the places on a slowly turning Earth. page.js puts it up and,
// if anything here fails, opens the first place instead. `earthlapse web` doesn't have a globe.
//
// three.min.js is three.js 0.188.0 with only the parts used here. To make it again, in an empty folder:
//   npm install three@0.188.0
//   echo 'export { BackSide, Mesh, PerspectiveCamera, RepeatWrapping, Scene, ShaderMaterial, SphereGeometry,
//     SRGBColorSpace, Texture, Vector3, Vector4, WebGLRenderer } from "three";' > parts.js
//   npx esbuild@0.28.2 parts.js --bundle --minify --format=esm --legal-comments=inline --outfile=three.min.js
// ../globe.py makes the pictures.

const RAD = Math.PI / 180;
const FRONT = { lat: 20, lon: 52 }; // where it starts: six of the eight places at once
const TURN = 3;                     // degrees a second while nobody touches it
const LENS = 30;                    // degrees between the top and the bottom of what the camera sees
const CLOSE = 0.42;                 // how high above the ground a flight ends; the Earth's radius is 1
const ABOVE = 0.75;                 // and how high it waits above a place whose pictures are still being made
const AROUND = 8;                   // degrees to each side that the sharper pictures in near/ cover, as in ../globe.py
const LATE = 15000;                 // a globe that isn't there after this long won't be waited for

const still = matchMedia("(prefers-reduced-motion: reduce)");
const wide = matchMedia("(min-width: 900px)"); // as in page.css

const GROUND = {
  vertexShader: `
    varying vec2 at;
    varying vec3 ground;
    void main() {
      at = vec2(uv.x, 1.0 - uv.y); // the pictures begin in the north
      ground = position;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`,
  fragmentShader: `
    uniform sampler2D earth, clouds, piece;
    uniform vec3 sun, spot;
    uniform vec4 where; // the piece's west and north edge and its size, as parts of the whole picture
    uniform float drift, hole, sharp;
    varying vec2 at;
    varying vec3 ground;
    void main() {
      vec3 up = normalize(ground), eye = normalize(cameraPosition - ground);
      vec3 color = texture2D(earth, at).rgb;
      vec2 in_piece = vec2(fract(at.x - where.x), at.y - where.y) / where.zw;
      vec2 rim = smoothstep(0.0, 0.2, in_piece) * smoothstep(1.0, 0.8, in_piece);
      color = mix(color, texture2D(piece, in_piece).rgb, sharp * rim.x * rim.y);
      float sea = smoothstep(0.001, 0.006, color.b - color.r);
      color = pow(color, vec3(0.8)) * 1.3;

      // The clouds and their shadow, with a hole in them over the place that is pointed at.
      float open = smoothstep(hole - 0.25, hole, acos(clamp(dot(up, spot), -1.0, 1.0)));
      float cloud = texture2D(clouds, at + vec2(drift, 0.0)).r * open;
      float shadow = texture2D(clouds, at + vec2(drift - 0.0035, -0.003)).r * open;
      color = mix(color * (1.0 - 0.45 * shadow), vec3(0.95), 0.9 * cloud);

      float light = dot(up, sun);
      color *= 0.14 + smoothstep(-0.25, 0.9, light);
      color += 0.10 * sea * (1.0 - cloud) * pow(max(dot(up, normalize(sun + eye)), 0.0), 50.0);

      // The air, which shows most where it is seen from the side.
      float edge = pow(1.0 - max(dot(up, eye), 0.0), 3.0);
      color = mix(color, vec3(0.30, 0.56, 1.0), 0.75 * edge * smoothstep(-0.5, 0.6, light));
      gl_FragColor = vec4(color, 1.0);
      #include <colorspace_fragment>
    }`,
};

const AIR = {
  vertexShader: `
    varying vec3 world;
    void main() {
      world = position;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`,
  fragmentShader: `
    uniform vec3 sun;
    varying vec3 world;
    void main() {
      vec3 ray = normalize(world - cameraPosition);
      vec3 near = cameraPosition - ray * dot(cameraPosition, ray); // the point of this line closest to the Earth
      float over = length(near) - 1.0;
      float glow = 0.6 * exp(-26.0 * over) * smoothstep(0.17, 0.0, over);
      gl_FragColor = vec4(0.36, 0.62, 1.0, glow * smoothstep(-0.9, 0.7, dot(normalize(near), sun)));
      #include <colorspace_fragment>
    }`,
};

const clamp = (x, low, high) => Math.min(high, Math.max(low, x));
const ease = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);
const shortest = (from, to) => ((((to - from + 180) % 360) + 360) % 360) - 180; // the short way round, in degrees
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

// A place as a direction from the middle of the Earth, matching how SphereGeometry lays its picture out.
function direction(lat, lon) {
  const [a, b] = [lat * RAD, lon * RAD];
  return [Math.cos(a) * Math.cos(b), Math.sin(a), -Math.cos(a) * Math.sin(b)];
}

function element(tag, className) {
  const made = document.createElement(tag);
  made.className = className;
  return made;
}

const address = (name) => new URL(name, import.meta.url).href;

function stylesheet(name) {
  return new Promise((loaded, failed) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = address(name);
    link.onload = loaded;
    link.onerror = () => failed(new Error(`${name} didn't load`));
    document.head.append(link);
  });
}

async function bitmap(name) {
  const response = await fetch(address(name));
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  return createImageBitmap(await response.blob());
}

// Puts the globe in front of `before`. `choose` is called with the place somebody clicks. What comes back:
// ready (fails if there can't be a globe), show(from), hide(), and fly(place, loaded), which says whether it got there.
// For a place somebody searched for: look(place) waits above it, sharpen(place) once its `ground` has come, and rise()
// goes up again if nothing came of it.
export function makeGlobe(places, choose, before) {
  const box = element("section", "globe");
  box.hidden = true;
  box.setAttribute("aria-label", "Globe");
  box.innerHTML = `
    <div class="sky">
      <div class="ball"></div>
      <canvas role="img" aria-label="A globe on which the places in the list are marked"></canvas>
      <div class="pins" aria-hidden="true"></div>
    </div>
    <div class="turn">
      <button type="button" class="spin">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path class="i-play" d="M8 5v14l11-7z"/><path class="i-pause" d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>
      </button>
      <p>Drag to turn it. Pick a place to watch it change.</p>
      <p class="from">Earth: NASA Earth Observatory. Clouds: NASA GIBS.</p>
    </div>`;
  const [sky, ball, canvas, layer, spin] = [".sky", ".ball", "canvas", ".pins", ".spin"].map((s) => box.querySelector(s));

  const pins = [];
  function pinFor(place) {
    let pin = pins.find((p) => p.place.id === place.id);
    if (!pin) {
      const [mark, name] = [element("div", "pin"), element("span", "")];
      mark.append(element("i", ""), name);
      layer.append(mark);
      pin = { mark, name, side: "right", x: 0, y: 0, facing: 0, front: false };
      pins.push(pin);
    }
    if (place.years) pin.made = place;
    pin.name.textContent = place.short || place.title;
    return Object.assign(pin, { place, spot: direction(...place.center), width: pin.name.offsetWidth });
  }
  places.forEach(pinFor);

  const view = { ...FRONT, high: 3 }; // what is under the middle of the picture, and how high the camera is above it
  const size = { width: 0, height: 0, across: 0, high: 3, name: 28 }; // across: the globe's diameter; high: from where it is that big
  let three = null;      // what draws it, once everything has loaded
  let turning = !still.matches;
  let running = false;   // frames are being drawn
  let seen = 1;          // how much of it is on the screen: on a phone it can be scrolled away
  let last = 0;          // when the last frame was drawn
  let active = null;     // the pin under the pointer, or of the card under it
  let aim = null;        // the pin to turn to, because its card is pointed at
  let drag = null;       // the finger or mouse that turns it
  let dragged = false;   // it has moved, so letting go isn't a click
  let touch = false;
  let push = 0;          // degrees a second it still turns after being let go
  let wait = 0;          // until when it stays as it was left
  let hole = 0;          // how far the clouds are gone, in radians around the place
  let flight = null;
  let leaving = 0;

  // ---- drawing ----

  function measure() {
    size.width = sky.clientWidth;
    size.height = sky.clientHeight;
    if (!size.width || !size.height) return;
    sky.style.setProperty("--half", `${size.width / 2}px`);
    const below = wide.matches ? 96 : 0; // on a wide screen the button and the text stand in the same box
    size.across = Math.min(0.84 * size.width, 0.9 * (size.height - below));
    size.high = 1 / Math.sin(Math.atan((size.across / size.height) * Math.tan((LENS / 2) * RAD))) - 1;
    if (!flight) view.high = size.high;
    ball.style.width = ball.style.height = `${size.across}px`;
    ball.style.top = `${(size.height - below) / 2}px`;
    for (const pin of pins) pin.width = pin.name.offsetWidth;
    size.name = pins[0].name.offsetHeight;
    if (!three) return;
    three.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    three.renderer.setSize(size.width, size.height, false);
    three.camera.setViewOffset(size.width, size.height, 0, below / 2, size.width, size.height);
  }

  function draw() {
    const { renderer, scene, camera, uniforms, point } = three;
    const from = direction(view.lat, view.lon), far = 1 + view.high;
    camera.position.set(from[0] * far, from[1] * far, from[2] * far);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    uniforms.sun.value.set(-0.55, 0.45, 0.8).normalize().applyQuaternion(camera.quaternion); // from over the left shoulder
    uniforms.hole.value = hole;
    renderer.render(scene, camera);
    for (const pin of pins) {
      point.set(...pin.spot).project(camera);
      pin.x = ((point.x + 1) / 2) * size.width;
      pin.y = ((1 - point.y) / 2) * size.height;
      pin.facing = dot(pin.spot, from);
      pin.front = pin.facing > 1 / far + 0.04; // not beyond the edge of the globe
      pin.mark.style.transform = `translate(${pin.x.toFixed(1)}px, ${pin.y.toFixed(1)}px)`;
      pin.mark.classList.toggle("front", pin.front);
    }
    nameThem();
  }

  // Every name that has room, beside its dot. The one pointed at comes first, then the ones nearest the middle.
  function nameThem() {
    const front = pins.filter((pin) => pin.front);
    front.sort((a, b) => (b === active) - (a === active) || b.facing - a.facing);
    const taken = front.map((pin) => ({ of: pin, left: pin.x - 9, right: pin.x + 9, top: pin.y - 9, bottom: pin.y + 9 }));
    const beside = (pin, side) => {
      const left = side === "right" ? pin.x + 13 : pin.x - 13 - pin.width;
      return { of: pin, left, right: left + pin.width, top: pin.y - size.name / 2, bottom: pin.y + size.name / 2 };
    };
    const fits = (name) => name.left > 4 && name.right < size.width - 4 && taken.every((other) =>
      other.of === name.of || other.left > name.right + 4 || other.right < name.left - 4 || other.top > name.bottom || other.bottom < name.top);
    for (const pin of front) {
      const other = pin.side === "right" ? "left" : "right";
      const side = [pin.side, other].find((s) => fits(beside(pin, s)));
      if (side) {
        pin.side = side;
        taken.push(beside(pin, side));
      }
      pin.mark.classList.toggle("named", Boolean(side) || pin === active);
      pin.mark.classList.toggle("left", pin.side === "left");
    }
  }

  function frame(now) {
    const passed = Math.min(0.05, (now - last) / 1000);
    last = now;
    const towards = (from, to, speed) => from + (to - from) * (1 - Math.exp(-passed * speed));
    let moving = true;
    if (flight) {
      advance(now);
      moving = !flight || !flight.waits || now < flight.start + flight.ms;
    } else {
      if (drag && dragged) {
        wait = now + 2500;
      } else if (aim) {
        view.lat = towards(view.lat, clamp(aim.place.center[0], -40, 40), 5);
        view.lon = towards(view.lon, view.lon + shortest(view.lon, aim.place.center[1]), 5);
        wait = now + 800;
      } else if (Math.abs(push) > 1) {
        view.lon += push * passed;
        push = towards(push, 0, 3);
        wait = now + 2500;
      } else if (now > wait && turning && !active) {
        view.lon -= TURN * passed; // the Earth turns to the east
        view.lat = towards(view.lat, FRONT.lat, 0.4);
      } else {
        moving = turning || now < wait;
      }
      if (turning) three.uniforms.drift.value += 0.0003 * passed;
      const wanted = active ? 0.45 : 0;
      if (Math.abs(hole - wanted) > 0.002) moving = true;
      hole = towards(hole, wanted, 4);
    }
    draw();
    running = moving && seen > 0 && !box.hidden;
    if (running) requestAnimationFrame(frame);
  }

  function wake() {
    if (running || !three || !seen || box.hidden) return;
    running = true;
    last = performance.now();
    requestAnimationFrame(frame);
  }

  // ---- flying to a place and back ----

  // The ground around a place in a sharper picture, for seeing it from close up. Without it, it's just less sharp.
  // The picture for a place that was searched for comes with it, a moment later.
  function sharpen(place) {
    const piece = place.searched ? place.ground : place;
    if (!three || three.piece === piece) return;
    const { uniforms, texture } = three;
    three.piece = piece;
    uniforms.sharp.value = 0;
    if (!piece) return;
    (place.searched ? Promise.resolve(piece) : bitmap(`near/${place.id}.webp`)).then((image) => {
      if (three.piece !== piece) return; // it is another one's turn by now
      if (uniforms.piece.value) uniforms.piece.value.dispose();
      uniforms.piece.value = texture(image, true);
      const [lat, lon] = place.center, side = AROUND / Math.cos(lat * RAD);
      uniforms.where.value.set((lon - side + 180) / 360, (90 - lat - AROUND) / 180, side / 180, AROUND / 90);
      uniforms.sharp.value = 1;
      wake();
    }).catch(() => { /* as said above */ });
  }

  function advance(now) {
    const t = (now - flight.start) / flight.ms;
    const there = ease(clamp(t, 0, 1));
    view.lat = flight.from.lat + flight.lat * there;
    view.lon = flight.from.lon + flight.lon * there;
    // Down: ever faster, and on past the end while the picture of the place grows over it. Up: slowing down.
    const dive = flight.waits ? there : flight.up ? 1 - (1 - Math.min(t, 1)) ** 3 : (Math.max(0, (flight.landed ? t : Math.min(t, 1)) - 0.12) / 0.88) ** 2;
    view.high = Math.max(0.05, flight.from.high * (flight.high / flight.from.high) ** dive);
    hole = flight.up ? 3.4 * (1 - there) : Math.max(flight.from.hole, 3.4 * there);
    if (t < 1 || flight.waits) return;
    if (flight.up) flight = null;
    else if (!flight.landed && (flight.loaded || now > flight.start + flight.ms + 3000)) {
      flight.landed = now;
      flight.start = now - flight.ms; // go on from here, however long the pictures took
      flight.done(true);
    }
  }

  // Ends whatever is going on. If that was waiting for pictures, the dot goes, or leads again to what it had before.
  function stop() {
    if (flight && flight.done && !flight.landed) flight.done(false);
    flight = null;
    box.classList.remove("flying");
    for (const pin of pins.filter((p) => !p.place.years)) {
      pin.mark.classList.remove("busy");
      if (pin.made) {
        pinFor(pin.made);
      } else {
        pin.mark.remove();
        pins.splice(pins.indexOf(pin), 1);
      }
    }
  }

  function point(pin) {
    if (pin === active) return;
    if (active) active.mark.classList.remove("on");
    active = pin;
    sky.classList.toggle("pointing", Boolean(pin));
    if (pin) {
      pin.mark.classList.add("on");
      if (three) three.uniforms.spot.value.set(...pin.spot);
      hole = Math.min(hole, 0.1);
      sharpen(pin.place);
    }
    wake();
  }

  // The way from here to a place: further round the Earth takes a little longer.
  function way(pin, high) {
    aim = null;
    push = 0;
    point(pin);
    box.classList.add("flying");
    const [lat, lon] = pin.place.center;
    const turn = Math.acos(clamp(dot(pin.spot, direction(view.lat, view.lon)), -1, 1)) / Math.PI;
    return { from: { ...view, hole }, lat: lat - view.lat, lon: shortest(view.lon, lon), high, start: performance.now(), ms: 1100 + 700 * turn };
  }

  function fly(place, loaded) {
    const pin = pinFor(place); // first, so that stop() keeps the dot that waited for these pictures
    stop();
    pin.mark.classList.remove("busy");
    if (!three || still.matches || seen < 0.4 || box.hidden) return Promise.resolve(true); // nobody would see it
    return new Promise((done) => {
      const mine = { ...way(pin, CLOSE), done };
      flight = mine;
      loaded.finally(() => { mine.loaded = true; });
      wake();
    });
  }

  function look(place) {
    stop();
    const pin = pinFor(place);
    if (!three || box.hidden) return;
    pin.mark.classList.add("busy");
    pin.width = pin.name.offsetWidth; // a long name is cut short there, to stay on the screen
    flight = { ...way(pin, ABOVE), waits: true };
    if (still.matches) Object.assign(flight, { high: view.high, ms: 1 }); // there at once
    wake();
  }

  function rise() {
    stop();
    aim = null;
    point(null);
    if (!three || box.hidden) return;
    flight = { up: true, from: { ...view }, lat: FRONT.lat - view.lat, lon: 0, high: size.high, start: performance.now(), ms: still.matches ? 1 : 1300 };
    wake();
  }

  function show(from) {
    clearTimeout(leaving);
    box.classList.remove("leaving");
    stop();
    aim = null;
    point(null);
    if (from) pinFor(from); // a place from a link may have been opened before the globe knew it
    box.hidden = false;
    measure();
    if (from && three && !still.matches) { // up from the place that was open
      const [lat, lon] = from.center;
      Object.assign(view, { lat, lon, high: CLOSE });
      three.uniforms.spot.value.set(...direction(lat, lon));
      sharpen(from);
      flight = { up: true, from: { ...view }, lat: FRONT.lat - lat, lon: 0, high: size.high, start: performance.now(), ms: 1300 };
    }
    wait = 0;
    wake();
  }

  function hide() {
    if (box.hidden) return;
    const landed = flight && flight.landed;
    const gone = () => {
      box.hidden = true;
      box.classList.remove("leaving");
      stop();
      point(null);
    };
    clearTimeout(leaving);
    if (landed) { // the picture of the place grows out of the ground while the globe fades
      before.classList.add("arriving");
      setTimeout(() => before.classList.remove("arriving"), 900);
    }
    if (!landed || !wide.matches) return gone(); // on a phone it makes room for the picture at once
    box.classList.add("leaving");
    leaving = setTimeout(gone, 500);
  }

  // ---- mouse and touch; with a keyboard, the list does it all ----

  function near(event) {
    const named = pins.find((pin) => pin.name === event.target);
    if (named) return named;
    const { left, top } = sky.getBoundingClientRect();
    let found = null, reach = touch ? 34 : 22;
    for (const pin of pins) {
      const away = Math.hypot(pin.x - (event.clientX - left), pin.y - (event.clientY - top));
      if (pin.front && away < reach) [found, reach] = [pin, away];
    }
    return found;
  }

  sky.addEventListener("pointerdown", (event) => {
    touch = event.pointerType === "touch";
    dragged = false;
    if (event.button !== 0 || flight || !three) return;
    push = 0;
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, time: event.timeStamp };
  });
  sky.addEventListener("pointermove", (event) => {
    if (flight || !three) return;
    if (!drag || drag.id !== event.pointerId) {
      if (event.pointerType === "mouse") point(near(event));
      return;
    }
    const [dx, dy] = [event.clientX - drag.x, event.clientY - drag.y];
    if (!dragged) {
      if (Math.hypot(dx, dy) < 5) return;
      dragged = true;
      sky.setPointerCapture(drag.id);
      sky.classList.add("dragging");
      point(null);
    }
    const degrees = 2 / size.across / RAD; // what a pixel is in the middle of the globe
    view.lon -= dx * degrees;
    view.lat = clamp(view.lat + dy * degrees, -75, 75);
    push = clamp((-1000 * dx * degrees) / Math.max(8, event.timeStamp - drag.time), -240, 240);
    Object.assign(drag, { x: event.clientX, y: event.clientY, time: event.timeStamp });
    wake();
  });
  for (const over of ["pointerup", "pointercancel"]) {
    sky.addEventListener(over, (event) => {
      if (!drag || drag.id !== event.pointerId) return;
      if (event.timeStamp - drag.time > 90 || still.matches) push = 0; // it was held still before it was let go
      drag = null;
      sky.classList.remove("dragging");
      wake();
    });
  }
  sky.addEventListener("pointerleave", () => { if (!drag && !flight) point(null); });
  sky.addEventListener("click", (event) => {
    if (dragged || !three || (flight && !flight.up)) return; // on the way to a place no other dot is to be seen
    const pin = near(event);
    if (pin) choose(pin.place);
  });

  // Pointing at a card in the list, or reaching it with Tab, turns the globe to its place.
  const cards = document.getElementById("cards");
  let soon = 0;
  const turnTo = (card) => {
    clearTimeout(soon);
    soon = setTimeout(() => {
      if (flight || box.hidden) return;
      aim = card ? pins.find((pin) => pin.place.id === card.dataset.id) : null;
      point(aim);
      wake();
    }, card ? 120 : 300);
  };
  cards.addEventListener("pointerover", (event) => { if (event.pointerType === "mouse") turnTo(event.target.closest(".card")); });
  cards.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") turnTo(null); });
  cards.addEventListener("focusin", (event) => { if (event.target.matches(":focus-visible")) turnTo(event.target.closest(".card")); });
  cards.addEventListener("focusout", () => turnTo(null));

  function drawSpin() {
    spin.classList.toggle("on", turning);
    spin.setAttribute("aria-label", turning ? "Stop the globe" : "Let the globe turn");
  }
  spin.addEventListener("click", () => {
    turning = !turning;
    wait = push = 0;
    drawSpin();
    wake();
  });
  drawSpin();

  // ---- loading ----

  async function load() {
    await stylesheet("globe.css");
    before.before(box);
    measure();
    const [parts, ground, cover] = await Promise.all([import("./three.min.js"), bitmap("earth-2048.webp"), bitmap("clouds.webp")]);
    const { BackSide, Mesh, PerspectiveCamera, RepeatWrapping, Scene, ShaderMaterial, SphereGeometry, SRGBColorSpace, Texture, Vector3, Vector4, WebGLRenderer } = parts;
    const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true });
    const texture = (image, colors) => {
      const made = new Texture(image);
      made.flipY = false; // the browser can't turn these over, so the shader reads them from the top
      made.wrapS = RepeatWrapping;
      made.anisotropy = 8;
      if (colors) made.colorSpace = SRGBColorSpace;
      made.needsUpdate = true;
      renderer.initTexture(made);
      return made;
    };
    const uniforms = {
      earth: { value: texture(ground, true) }, clouds: { value: texture(cover, false) }, piece: { value: null },
      sun: { value: new Vector3() }, spot: { value: new Vector3(1, 0, 0) }, where: { value: new Vector4(0, 0, 1, 1) },
      drift: { value: 0 }, hole: { value: 0 }, sharp: { value: 0 },
    };
    const scene = new Scene();
    scene.add(new Mesh(new SphereGeometry(1, 128, 96), new ShaderMaterial({ ...GROUND, uniforms })));
    scene.add(new Mesh(new SphereGeometry(1.17, 96, 64), new ShaderMaterial({ ...AIR, uniforms, side: BackSide, transparent: true, depthWrite: false })));
    three = { renderer, scene, camera: new PerspectiveCamera(LENS, 1, 0.01, 50), uniforms, texture, piece: null, point: new Vector3() };

    canvas.addEventListener("webglcontextrestored", wake); // a phone can take the graphics chip away for a while
    new ResizeObserver(() => { if (!box.hidden) { measure(); if (size.width) draw(); } }).observe(sky);
    new IntersectionObserver((entries) => {
      seen = entries.at(-1).intersectionRatio;
      if (!seen && flight && flight.done) flight.done(true); // scrolled away on the way: open the place without it
      wake();
    }, { threshold: [0, 0.4, 0.8] }).observe(sky);
    measure();
    if (!still.matches) { // it comes in turning, and slows down to its own pace
      view.lon = FRONT.lon + 110;
      flight = { up: true, from: { ...view, high: size.high * 1.5 }, lat: 0, lon: -110, high: size.high, start: performance.now(), ms: 2200 };
    }
    if (!box.hidden) draw();
    box.classList.add("ready");
    wake();
    if (wide.matches) {
      bitmap("earth-4096.webp").then((sharp) => {
        const old = uniforms.earth.value;
        uniforms.earth.value = texture(sharp, true);
        old.dispose();
        if (!box.hidden && !running) draw();
      }).catch(() => { /* the smaller one stays */ });
    }
  }

  const ready = Promise.race([
    load(),
    new Promise((_, failed) => { setTimeout(() => failed(new Error("the globe took too long")), LATE); }),
  ]);
  return { ready, show, hide, fly, look, sharpen, rise };
}
