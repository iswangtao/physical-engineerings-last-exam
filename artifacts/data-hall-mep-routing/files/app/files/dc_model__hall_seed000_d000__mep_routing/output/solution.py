import ifcopenshell
import numpy as np

# Create a new IFC file
model = ifcopenshell.file(schema='IFC4')

# Define the data hall dimensions
hall_length = 27000  # in millimeters
hall_width = 21000  # in millimeters

# Define the rack positions and dimensions
rack_positions = [
    # Example rack positions (x, y, z) in millimeters
    (1000, 1000, 0),
    (1000, 3000, 0),
    # Add more rack positions as needed
]

# Define the service routes
# Power busway route
busway_segments = [
    # Example segments (start_x, start_y, start_z, end_x, end_y, end_z)
    (1000, 1000, 2600, 1000, 3000, 2600),
    # Add more segments as needed
]

# Chilled water pipe route
chilled_water_segments = [
    # Example segments (start_x, start_y, start_z, end_x, end_y, end_z)
    (1000, 1000, 2600, 1000, 3000, 2600),
    # Add more segments as needed
]

# Telecom cable tray route
telecom_tray_segments = [
    # Example segments (start_x, start_y, start_z, end_x, end_y, end_z)
    (1000, 1000, 2600, 1000, 3000, 2600),
    # Add more segments as needed
]

# Add racks to the model
for x, y, z in rack_positions:
    rack = model.createIfcFurniture(
        name="Rack",
        object_type="Rack",
        location=model.createIfcLocalPlacement(
            placement_of= model.createIfcPoint(
                x=x, y=y, z=z
            ),
            relative_placement= model.createIfcAxis2Placement3D(
                location= model.createIfcPoint(
                    x=0, y=0, z=0
                ),
                x_axis= model.createIfcDirection(
                    x=1, y=0, z=0
                ),
                y_axis= model.createIfcDirection(
                    x=0, y=1, z=0
                ),
                z_axis= model.createIfcDirection(
                    x=0, y=0, z=1
                )
            )
        )
    )

# Add service routes to the model
for start_x, start_y, start_z, end_x, end_y, end_z in busway_segments:
    busway = model.createIfcBuildingElementProxy(
        name="Power Busway",
        object_type="Busway",
        location=model.createIfcLocalPlacement(
            placement_of= model.createIfcPoint(
                x=start_x, y=start_y, z=start_z
            ),
            relative_placement= model.createIfcAxis2Placement3D(
                location= model.createIfcPoint(
                    x=0, y=0, z=0
                ),
                x_axis= model.createIfcDirection(
                    x=1, y=0, z=0
                ),
                y_axis= model.createIfcDirection(
                    x=0, y=1, z=0
                ),
                z_axis= model.createIfcDirection(
                    x=0, y=0, z=1
                )
            )
        )
    )

for start_x, start_y, start_z, end_x, end_y, end_z in chilled_water_segments:
    chilled_water = model.createIfcBuildingElementProxy(
        name="Chilled Water Pipe",
        object_type="Pipe",
        location=model.createIfcLocalPlacement(
            placement_of= model.createIfcPoint(
                x=start_x, y=start_y, z=start_z
            ),
            relative_placement= model.createIfcAxis2Placement3D(
                location= model.createIfcPoint(
                    x=0, y=0, z=0
                ),
                x_axis= model.createIfcDirection(
                    x=1, y=0, z=0
                ),
                y_axis= model.createIfcDirection(
                    x=0, y=1, z=0
                ),
                z_axis= model.createIfcDirection(
                    x=0, y=0, z=1
                )
            )
        )
    )

for start_x, start_y, start_z, end_x, end_y, end_z in telecom_tray_segments:
    telecom_tray = model.createIfcBuildingElementProxy(
        name="Telecom Cable Tray",
        object_type="Cable Tray",
        location=model.createIfcLocalPlacement(
            placement_of= model.createIfcPoint(
                x=start_x, y=start_y, z=start_z
            ),
            relative_placement= model.createIfcAxis2Placement3D(
                location= model.createIfcPoint(
                    x=0, y=0, z=0
                ),
                x_axis= model.createIfcDirection(
                    x=1, y=0, z=0
                ),
                y_axis= model.createIfcDirection(
                    x=0, y=1, z=0
                ),
                z_axis= model.createIfcDirection(
                    x=0, y=0, z=1
                )
            )
        )
    )

# Write the IFC file
def write_ifc_file(output_path):
    model.write(output_path)

if __name__ == "__main__":
    import sys
    output_path = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"
    write_ifc_file(output_path)
