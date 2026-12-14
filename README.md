# Final Project Plan - Idea 32, Bike Transit Map

## Idea from the Website
32. Bike Transit Map
Dr. Bowers wants to be able to create a map of a community (e.g. Harrisonburg) that encodes vetted/safe/efficient bike routes. Then a visitor to the app, planning their ride would tell the thing the begin and end, and the app would try to keep them on the vetted routes as much as possible.

Client (other than Dr. Stewart)
Dr. Bowers

(Just write your [Plan](https://w3.cs.jmu.edu/cs347/f26/project/plan/) right here in this README. You can edit this file however you like.)

## Sketch
Desktop View: ![Desktop View](/bookkeeping/images/Desktop.png.png)
Mobile View: ![Mobile View](/bookkeeping/images/Mobile.png)

## Narrative

Your **project narrative** must begin with the project title, your team name, and the student names and include the following sections (about 200 words each):

* Purpose
The main idea of our project is to create a bike transit map that is abstracted like a subway map.  This map will encode vetted, safe, efficient bike routes.  Currently, if you use Google Maps, Apple Maps, etc. for bike routes, the most efficient bike route may not be the safest.  This web app will benefit new people in the community and provide better context for more enjoyable, safer bike trips.  Common problems with bike maps include information overload or ignoring unsafe areas, routes with high elevation, etc.  Other bike maps also don't factor in shortcuts or other user tips.  While there is a bike map produced by Harrisonburg Department of Public Transportation (HDPT), it provides too much information and has no nuance.  If this app grows in popularity, it could motivate more people to use bicycles, and we could gather data to provide HDPT for future reference.
 
* Users
The primary users of our application will be locals, visitors, students, and professors who live in the Harrisonburg community.  Locals and students both have separate needs for this app.  For example, locals will most likely want to stay within town lines and avoid high-traffic areas around campus.  They will likely be coming and going from their home or workplace.  Students, however, will most likely want to stay near campus and are coming and going from class.  Students will also frequent different places than locals.  This application will improve these users' experience by letting them easily route their bike path to best match their lifestyle.

* Features
- These bike routes will be differentiated by different colors
- Ex: ![DC Metro Map](/bookkeeping/images/DCMetro.png)
- Users can select routes and receive directions as they travel. While riding, the app shows turn-by-turn directions along the vetted routes (e.g. ‘In 300 ft, turn left onto Main St’), plus route-level cues for transfers and arrival.
- Users will be able to give their opinion on different bike routes.  For example, if a cyclist felt unsafe on the green route, they can add comments or mark said area. All users will be able to see these comments/marks.
- Examples of things users can mark include high-traffic areas, gravel paths, mean dogs, etc.
- Version 2 - While users are on their route, the app will speak directions so they know where to go next.  The app will also tell users when they can switch routes mid-ride.
- Different line types on the bike map can indicate a route's safety. For example, a dashed line might indicate rough terrain.
- The app can suggest different routes based on the user’s comfort level by using a comfort score.
- Navigation. Riders choose a start and end station on our network, and the app computes a path over our vetted-route graph using our own implementation of Dijkstra's algorithm. While riding, the app gives turn-by-turn directions along the vetted routes (e.g. "In 300 ft, turn left onto Main St") plus cues for transfers and arrival, based on the rider's GPS position. Turn instructions are generated once with openrouteservice when we build each route and stored in our database, so no outside navigation service is used during rides. Version 2 reads directions aloud using the browser's built-in Web Speech API. We will not give directions to the first station (riders get there on their own, like walking to a subway stop) or reroute riders who leave the network. The route network is curated by our team with Dr. Bowers, using the City of Harrisonburg's Community Bike Map as a starting point.


* Data
See our data model here: ![Data model](/bookkeeping/images/DataModel.jpeg)
Users will be able to do CRUD operations on any data within the user entity with the exception of ID.  So they can create, read, update and delete their own username, password, previous routes, saved routes, marked locations, and comfortability.  Users will also be able to do CRUD operations on their own comments.

An example of this data using the user entity:
- ID: 1234
- Username: biker_24
- Password: I_lov3-bIkIng43
- Prev_routes: route_id: 23, route_id, 45, route_id: 32
- Saved_routes: route_id: 52, route_id, 1, route_id: 35
- marked_locations : Location_id: 234, location_id: 39
- Comfortability: 2
- Comments: comment_id: 23, comment_id: 64

We plan to limit out web app to the Harrisonburg metro area to begin, and users should be able to place a route to ride on in this area. If we were to expand our web app's scope, users should be able to place routes wherever they would like.


## Claims
Our claims will be:
Basic claims B10 - B121
- I89: Application passes manual a11y testing(?)
- I100: Application has in-app documentation
- I60: Application has data import/export. Riders upload GeoJSON route files (from geojson.io or the team's waypoints.json format) at `/routes/import/` and download any route they can see as GeoJSON from its detail page. Each of the 10 route colors has a hex code (red `#FF0000`, blue `#0000FF`, ...): the import form's Color menu shows it with a color swatch, exported files include `color_hex` and geojson.io's `stroke` so the line keeps its color in geojson.io, and imported files can give a color as a name or a hex code (in `color`, `color_hex` or `stroke`). A name typed on the form replaces the names in the file. See `catalog/route_import.py`.
- I90: Application is mobile-responsive
- I160: Application has an audit trail recording who created, changed, or deleted route, waypoint, location, comment, or user data; administrators can review it in Django Admin.
- I180: Application has comprehensive logging. Every request is logged with its method, path, view, status, response time, user and request ID, plus a plain-English note of what it did (e.g. `POST /accounts/login/ -> 302 in 41ms (login, user 1) - user "rider" logged in via login form`). Logins, logouts and failed logins record how they happened (login form, admin or sign up); route import/edit/delete, feedback, profile and account changes, rides and notification changes are logged as named events; database health-check failures and push errors are logged too. Passwords, feedback text and push endpoints are never logged. Where logs go is set from the environment: console by default, and in production `LOG_HANDLERS=console,file` also writes them to a file (`LOG_FILE`). `LOG_FORMAT` picks JSON (production) or plain text (local development). See `biketransit/logging_config.py` and `.env.example`.
- I20: Application has search functionality
- I30: Application has user profiles (comfortability, etc.)
- I130: Application has data visualization (idk how smart this is of an idea but I love visualization!)
- I170: Application has internationalization (considering we go to school in a multicultural city this is a good idea)
- S80: Notifications (via Push)????? (construction, accident ahead, etc.)
- S40 for crowdsourcing and maintenance.
- Also a claim: Text-to-speech


References are optional, but you may include "Works Cited" if that simplifies the explanation.